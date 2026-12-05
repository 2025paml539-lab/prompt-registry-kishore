"""One-command entry point:  python evaluate.py --model <name|all> --prompt <id|all> --prompt-version <semver|latest|all> [--repair]"""
import sys

from eval.evaluate import main

if __name__ == "__main__":
    sys.exit(main())
