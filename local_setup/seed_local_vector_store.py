import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "ela_rag_docker"
DEFAULT_CSV = REPO_ROOT / "datasets" / "processed_dataset2_train_data.csv"

sys.path.insert(0, str(BACKEND_DIR))


def main():
    parser = argparse.ArgumentParser(description="Seed the local FAISS vector store from a CSV dataset.")
    parser.add_argument(
        "--max-rows",
        type=int,
        default=10000,
        help="Maximum number of CSV rows to ingest. Default: 10000.",
    )
    parser.add_argument(
        "--csv",
        default=str(DEFAULT_CSV),
        help="Path to the local CSV dataset.",
    )

    args = parser.parse_args()

    if not Path(args.csv).exists():
        raise FileNotFoundError(f"CSV file not found: {args.csv}")

    os.chdir(BACKEND_DIR)

    from csv_batch_ingestion import ingest_csv_documents

    ingest_csv_documents(
        max_rows=args.max_rows,
        csv_url=args.csv,
    )


if __name__ == "__main__":
    main()