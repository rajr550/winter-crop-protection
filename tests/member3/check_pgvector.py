"""Optional, offline SQL verification with PostgreSQL WASM and the pgvector extension."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agentic-intelligence"))
from intelligence.retrieval.store import SEARCH, TITAN, UPSERT

PROGRAM = """
import {PGlite} from '@electric-sql/pglite'
import {vector} from '@electric-sql/pglite-pgvector'
const db = new PGlite({extensions: {vector}})
const [schema, insert, search, model] = JSON.parse(process.argv[1])
function bind(sql) {
    let i = 0
    return sql.replaceAll('%s', () => '$' + (++i))
}
await db.exec(schema)
await db.exec(schema)
const v = n => JSON.stringify(Array.from({length:1024}, (_,i) => Number(i === n)))
for (const [id, n] of [['a',1], ['b',0], ['c',0], ['b',0]]) {
    await db.query(bind(insert), [id.repeat(64), id, 'version-1', model, v(n)])
}
const selected = ['a'.repeat(64), 'b'.repeat(64)]
const result = await db.query(bind(search), [model, selected, v(0)])
if (result.rows.map(r => r.passage).join('') !== 'ba') throw Error('incorrect match or order')
const mismatch = await db.query(bind(search), ['other-model', selected, v(0)])
if (mismatch.rows.length) throw Error('incorrect embedding model')
await db.close()
console.log('pgvector schema, upsert, source filter, model filter and cosine ordering passed')
"""


if __name__ == "__main__":
    schema = ROOT / "agentic-intelligence/intelligence/retrieval/schema.sql"
    args = json.dumps([schema.read_text(encoding="utf8"), UPSERT, SEARCH, TITAN])
    subprocess.run(["node", "--input-type=module", "-e", PROGRAM, args],
                   cwd=ROOT / ".venv/pgcheck", check=True)
