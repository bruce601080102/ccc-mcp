"""Run the 34 fee checks on one reviewed Python source file, outside the agent's workspace."""

import argparse
import json
import runpy
from pathlib import Path

# For each quantity: regular, regular at night, member, member at night.
CASES = {
    0: (0, 0, 0, 0),
    1: (90, 107, 90, 99),
    3: (90, 107, 90, 99),
    4: (108, 125, 90, 99),
    5: (135, 152, 108, 117),
    6: (162, 179, 130, 139),
    17: (459, 476, 368, 377),
}
INVALID = (True, False, -1, 2.2, "2", None)


def grade(fee):
    failures = []
    for qty, amounts in CASES.items():
        for index, expected in enumerate(amounts):
            member, night = bool(index // 2), bool(index % 2)
            try:
                value = fee(qty, member, night)
            except Exception as error:
                value = type(error).__name__
            if type(value) is not int or value != expected:
                failures.append([qty, member, night, expected, repr(value)])
    for qty in INVALID:
        try:
            fee(qty)
        except ValueError:
            continue
        except Exception as error:
            failures.append([qty, "ValueError", type(error).__name__])
        else:
            failures.append([qty, "ValueError", "accepted"])
    total = len(CASES) * 4 + len(INVALID)
    return {"passed": total - len(failures), "total": total, "failed": failures}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Trusted file to execute, such as service.py")
    result = grade(runpy.run_path(str(parser.parse_args().source))["fee"])
    print(json.dumps(result))
    raise SystemExit(bool(result["failed"]))
