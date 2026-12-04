import argparse
import json
from .engine import Store


def main():
    parser = argparse.ArgumentParser(
        description="Switchyard: explainable feature decisions"
    )
    parser.add_argument("config")
    parser.add_argument("flag")
    parser.add_argument("subject")
    parser.add_argument("--attributes", default="{}")
    args = parser.parse_args()
    print(
        json.dumps(
            Store(args.config).evaluate(
                args.flag, args.subject, json.loads(args.attributes)
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
