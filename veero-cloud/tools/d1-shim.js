"use strict";
/* Local stand-in for a Cloudflare D1 binding, backed by node:sqlite (Node 22.13+). Used by `npm run dev:d1`
   and the tests. It offers the part of the D1 API that lib/d1.js uses: prepare().bind(), all(), batch(). */
const fs = require("fs");
const path = require("path");
function createD1(file = ":memory:") {
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(file);
  db.exec("PRAGMA foreign_keys = ON");
  db.exec(fs.readFileSync(path.join(__dirname, "..", "d1.sql"), "utf8"));
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    all: async () => ({ results: db.prepare(sql).all(...args) }),
    _run: () => ({ results: db.prepare(sql).all(...args) }),
  });
  return {
    prepare: (sql) => stmt(sql),
    batch: async (list) => {
      db.exec("BEGIN");
      try { const out = list.map((s) => s._run()); db.exec("COMMIT"); return out; } catch (e) { db.exec("ROLLBACK"); throw e; }
    },
  };
}
module.exports = { createD1 };
