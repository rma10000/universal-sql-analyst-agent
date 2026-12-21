import re
from typing import TypedDict
import pandas as pd
from sklearn.ensemble import IsolationForest
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, END

from src.data_engine import DataEngine
from src.security import SecurityGuard
from src.memory import ErrorMemoryStore


class AnalystState(TypedDict):
    question: str
    schema: str
    lessons: list[dict]
    generated_sql: str
    error_log: str
    last_failed_sql: str
    last_error_msg: str
    retry_count: int
    blocked: bool
    block_reason: str
    result_records: list[dict]
    anomalies: list[str]
    coaching_notes: list[str]


class SQLAnalystAgent:
    def __init__(
        self,
        engine: DataEngine,
        security: SecurityGuard,
        memory: ErrorMemoryStore,
        model_name: str = "qwen2.5-coder:3b",
        max_retries: int = 3,
    ) -> None:
        self.engine = engine
        self.security = security
        self.memory = memory
        self.llm = ChatOllama(model=model_name, temperature=0)
        self.max_retries = max_retries
        self.graph = self._build_graph()

    @staticmethod
    def _extract_sql(raw_text: str) -> str:
        match = re.search(r"```(?:sql)?\s*(.*?)```", raw_text, re.DOTALL | re.IGNORECASE)
        sql = match.group(1) if match else raw_text
        return sql.strip().rstrip(";")

    def _guard_node(self, state: AnalystState) -> dict:
        verdict = self.security.check_prompt(state["question"])
        if not verdict.allowed:
            return {"blocked": True, "block_reason": verdict.reason}
        lessons = self.memory.retrieve_lessons(state["question"])
        return {"blocked": False, "lessons": lessons}

    def _generate_node(self, state: AnalystState) -> dict:
        lesson_text = ""
        if state["lessons"]:
            formatted = [f"- Past issue: {m['error_msg']} -> Fix: {m['fixed_sql']}" for m in state["lessons"]]
            lesson_text = "Learned database rules from past queries:\n" + "\n".join(formatted) + "\n\n"

        repair_text = ""
        if state["error_log"]:
            repair_text = (
                f"Your previous SQL failed:\n{state['generated_sql']}\n"
                f"Error: {state['error_log']}\n"
                "Fix the SQL query. Remember to wrap dirty currency strings in clean_num(col) "
                "and mixed date strings in clean_date(col).\n\n"
            )

        prompt = (
            "You are a DuckDB SQL analyst. Output ONLY a single valid read-only SELECT query with no explanation.\n"
            "Available helper macros:\n"
            "- clean_num(col): strips currency symbols (£, $, €, ¥), commas, and spaces into DOUBLE.\n"
            "- clean_date(col): parses YYYY-MM-DD, DD/MM/YYYY, MM/DD/YYYY, DD-MM-YYYY into DATE.\n\n"
            f"Database Schema:\n{state['schema']}\n\n"
            f"{lesson_text}"
            f"{repair_text}"
            f"User Question: {state['question']}"
        )
        response = self.llm.invoke(prompt).content
        sql = self._extract_sql(response)
        return {"generated_sql": sql}

    def _execute_node(self, state: AnalystState) -> dict:
        ast_check = self.security.check_sql_ast(state["generated_sql"])
        if not ast_check.allowed:
            if "Forbidden SQL operation" in ast_check.reason or "is blocked" in ast_check.reason:
                return {"blocked": True, "block_reason": ast_check.reason}
            return {
                "error_log": ast_check.reason,
                "last_failed_sql": state["generated_sql"],
                "last_error_msg": ast_check.reason,
                "retry_count": state["retry_count"] + 1,
            }

        try:
            df = self.engine.execute_readonly(state["generated_sql"])
            return {
                "error_log": "",
                "result_records": df.to_dict(orient="records"),
            }
        except Exception as exc:
            err_str = str(exc)
            return {
                "error_log": err_str,
                "last_failed_sql": state["generated_sql"],
                "last_error_msg": err_str,
                "retry_count": state["retry_count"] + 1,
            }

    def _analyze_and_coach_node(self, state: AnalystState) -> dict:
        notes = []
        if state["retry_count"] > 0 and state["last_failed_sql"]:
            self.memory.record_fix(
                question=state["question"],
                failed_sql=state["last_failed_sql"],
                error_msg=state["last_error_msg"],
                fixed_sql=state["generated_sql"],
                schema_context=state["schema"],
            )
            notes.append(
                f"Self-healed query after {state['retry_count']} retry(s) and saved fix to error memory."
            )

        for lesson in state["lessons"]:
            notes.append(f"Applied learned database rule: {lesson['error_msg']}")

        if "clean_num(" in state["generated_sql"].lower():
            notes.append("Coaching tip: Currency symbols are stored as text; consider normalizing columns to DOUBLE.")
        if "clean_date(" in state["generated_sql"].lower():
            notes.append("Coaching tip: Mixed date strings detected; standardize upstream dates to ISO YYYY-MM-DD.")

        anomalies = []
        df = pd.DataFrame(state["result_records"])
        numeric_df = df.select_dtypes(include=["number"]).dropna()
        if len(numeric_df) >= 5:
            iso = IsolationForest(contamination=0.15, random_state=42)
            preds = iso.fit_predict(numeric_df)
            outlier_indices = [idx for idx, flag in enumerate(preds) if flag == -1]
            for idx in outlier_indices:
                anomalies.append(f"Statistical outlier detected in row {idx}: {numeric_df.iloc[idx].to_dict()}")

        return {"coaching_notes": notes, "anomalies": anomalies}

    def _route_after_guard(self, state: AnalystState) -> str:
        return END if state["blocked"] else "generate"

    def _route_after_execute(self, state: AnalystState) -> str:
        if state["blocked"]:
            return END
        if state["error_log"] and state["retry_count"] < self.max_retries:
            return "generate"
        if state["error_log"]:
            return END
        return "analyze"

    def _build_graph(self):
        workflow = StateGraph(AnalystState)
        workflow.add_node("guard", self._guard_node)
        workflow.add_node("generate", self._generate_node)
        workflow.add_node("execute", self._execute_node)
        workflow.add_node("analyze", self._analyze_and_coach_node)

        workflow.set_entry_point("guard")
        workflow.add_conditional_edges("guard", self._route_after_guard)
        workflow.add_edge("generate", "execute")
        workflow.add_conditional_edges("execute", self._route_after_execute)
        workflow.add_edge("analyze", END)

        return workflow.compile()

    def ask(self, question: str) -> AnalystState:
        initial_state: AnalystState = {
            "question": question,
            "schema": self.engine.get_schema_summary(),
            "lessons": [],
            "generated_sql": "",
            "error_log": "",
            "last_failed_sql": "",
            "last_error_msg": "",
            "retry_count": 0,
            "blocked": False,
            "block_reason": "",
            "result_records": [],
            "anomalies": [],
            "coaching_notes": [],
        }
        return self.graph.invoke(initial_state)
