import json
import sqlite3
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import meeting_infra as mi  # noqa: E402


def mem():
    db = sqlite3.connect(":memory:")
    db.executescript("""CREATE TABLE tasks(id INTEGER PRIMARY KEY, status TEXT, owner TEXT, path TEXT, created INT, updated INT, done INT, text TEXT);
CREATE TABLE audits(id INTEGER PRIMARY KEY, kind TEXT, task_id INT, round INT, status TEXT);
CREATE TABLE messages(id INTEGER PRIMARY KEY, ts INT, kind TEXT, text TEXT, task_id INT, meta TEXT);""")
    return db


class T(unittest.TestCase):
    def test_debate_round_and_no_text(self):
        db, now = mem(), int(time.time() * 1000)
        db.execute("INSERT INTO tasks VALUES(5,'working','Muse','debate',?,?,NULL,'비밀 질문 제목')", (now, now))
        db.execute("INSERT INTO audits VALUES(1,'debate',5,2,'pending')")
        out = mi.build(db, {}, now, True, 1, True)
        self.assertEqual((out["tasks"][0]["step"], out["tasks"][0]["round"], out["rack"]), (1, 2, "yellow"))
        self.assertNotIn("비밀", json.dumps(out, ensure_ascii=False))

    def test_stuck_is_red_and_server_down(self):
        db, now = mem(), int(time.time() * 1000)
        db.execute("INSERT INTO tasks VALUES(6,'working','Duet',NULL,?,?,NULL,'x')", (now - 3600_000, now - 40 * 60000))
        self.assertTrue(mi.build(db, {}, now, True, 0, True)["tasks"][0]["bad"])
        self.assertEqual(mi.build(mem(), {}, now, False, None, False)["rack"], "red")

    def test_handoff_stage(self):
        t = {"id": 1, "status": "working", "owner": "Duet", "path": None}
        self.assertEqual(mi.task_stage(t, 0, False, 0, ["pending"])["step"], 4)
        self.assertTrue(mi.task_stage(t, 0, False, 0, ["failed"])["bad"])


if __name__ == "__main__":
    unittest.main()
