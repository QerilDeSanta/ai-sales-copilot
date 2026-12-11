"""One-off migration: replace the old English script name in call history.

Call rows store the script name as it was at call time, so calls recorded
before the scripts were translated still show "SaaS Discovery Call".
"""

import os
import sqlite3

from app.engines.scripts import get_script

OLD_NAMES = {"SaaS Discovery Call"}


def main() -> None:
    path = os.environ.get("COPILOT_DB_PATH") or os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "ai-sales-copilot", "copilot.db"
    )
    if not os.path.exists(path):
        print("no database at", path)
        return

    conn = sqlite3.connect(path)
    try:
        updated = 0
        for script_id, old_name in conn.execute(
            "select distinct script_id, script_name from calls"
        ):
            if old_name not in OLD_NAMES:
                continue
            new_name = get_script(script_id).name
            if new_name == old_name:
                continue
            cur = conn.execute(
                "update calls set script_name = ? where script_id = ? and script_name = ?",
                (new_name, script_id, old_name),
            )
            updated += cur.rowcount
            print(f"{script_id}: {old_name!r} -> {new_name!r} ({cur.rowcount} rows)")
        conn.commit()
        print(f"updated {updated} row(s)")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
