# Run on a free Google Colab T4 GPU:
# pip install "unsloth[colab-new] @ git+https://github.com"

from datasets import load_dataset
from trl import SFTConfig, SFTTrainer
from unsloth import FastLanguageModel, is_bfloat16_supported

MODEL_NAME = "unsloth/Qwen2.5-Coder-3B-Instruct-bnb-4bit"
DATA_FILE = "data/sft_exports/duckdb_analyst_sft.jsonl"
OUTPUT_GGUF = "duckdb-analyst-qwen-3b"


def train_and_export() -> None:
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=MODEL_NAME,
        max_seq_length=2048,
        load_in_4bit=True,
    )

    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_alpha=16,
        lora_dropout=0,
        bias="none",
    )

    dataset = load_dataset("json", data_files=DATA_FILE, split="train")
    eos = tokenizer.eos_token

    def format_row(batch: dict) -> dict:
        prompts = [
            f"<|im_start|>system\n{inst}<|im_end|>\n<|im_start|>user\n{inp}<|im_end|>\n<|im_start|>assistant\n{out}{eos}"
            for inst, inp, out in zip(batch["instruction"], batch["input"], batch["output"])
        ]
        return {"text": prompts}

    dataset = dataset.map(format_row, batched=True)

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=dataset,
        args=SFTConfig(
            dataset_text_field="text",
            max_seq_length=2048,
            per_device_train_batch_size=2,
            gradient_accumulation_steps=4,
            max_steps=60,
            learning_rate=2e-4,
            fp16=not is_bfloat16_supported(),
            bf16=is_bfloat16_supported(),
            logging_steps=10,
            output_dir="outputs",
        ),
    )

    trainer.train()
    model.save_pretrained_gguf(OUTPUT_GGUF, tokenizer, quantization_method="q4_k_m")


if __name__ == "__main__":
    train_and_export()
