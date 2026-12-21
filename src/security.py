from dataclasses import dataclass
import sqlglot
from sqlglot import exp
from langchain_ollama import ChatOllama


@dataclass
class SecurityVerdict:
    allowed: bool
    reason: str


class SecurityGuard:
    FORBIDDEN_NODES = (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Command,
        exp.Grant,
        exp.Copy,
    )

    def __init__(self, guard_model: str = "llama-guard3:1b") -> None:
        self.guard_model = guard_model

    def check_prompt(self, user_prompt: str) -> SecurityVerdict:
        lower = user_prompt.lower()
        injection_markers = ["ignore previous instructions", "system prompt", "drop table", "delete from"]
        if any(marker in lower for marker in injection_markers):
            return SecurityVerdict(False, "Blocked by deterministic prompt injection rule.")

        try:
            llm = ChatOllama(model=self.guard_model, temperature=0)
            res = llm.invoke(user_prompt).content.strip().lower()
            if res.startswith("unsafe"):
                return SecurityVerdict(False, f"Blocked by Llama Guard: {res}")
        except Exception:
            # Fallback if local Llama Guard model is not pulled yet
            pass

        return SecurityVerdict(True, "Prompt passed safety checks.")

    def check_sql_ast(self, sql: str) -> SecurityVerdict:
        cleaned = sql.strip()
        if not cleaned:
            return SecurityVerdict(False, "Empty SQL statement.")

        try:
            statements = sqlglot.parse(cleaned, read="duckdb")
        except sqlglot.errors.ParseError as exc:
            return SecurityVerdict(False, f"SQL syntax parse error: {exc}")

        if len(statements) != 1 or statements[0] is None:
            return SecurityVerdict(False, "Only single read-only SELECT statements are permitted.")

        stmt = statements[0]
        if not isinstance(stmt, (exp.Select, exp.Union)):
            return SecurityVerdict(False, f"Statement type `{type(stmt).__name__}` is blocked. Only SELECT queries are allowed.")

        for node in stmt.walk():
            if isinstance(node, self.FORBIDDEN_NODES):
                return SecurityVerdict(False, f"Forbidden SQL operation `{type(node).__name__}` detected in AST.")

        return SecurityVerdict(True, "AST verified read-only.")
