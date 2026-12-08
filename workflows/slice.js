export const meta = { name: 'slice', description: 'janus: one grant runs one slice: the issued order tokens, in order', phases: [{ title: 'Build' }] }
// The args are janus's, rebuilt from its ledger (spec 16.2). Each agent's prompt is its
// token and nothing else. A status read here is the agent's own last line, untrusted:
// janus decides at `janus order`, and a refused order ends the run.
const A = typeof args === 'string' ? JSON.parse(args) : (args || {})
const said = (r) => { const m = /STATUS\s+([a-z_]+)/i.exec(String(r || '')); return m ? m[1].toLowerCase() : null }
const run = async (tok, type) => said(await agent(tok, { label: tok, phase: 'Build', agentType: 'janus:' + type }))
phase('Build')
for (const s of A.steps || []) {
  if (s.b) {
    const b = await run(s.b, 'builder')
    if (b && b !== 'done') return { stopped: s.b, status: b }
  }
  if (s.j) {
    let v = await run(s.j, 'judge')
    if (v === 'reject' && s.rb && s.rj) {
      const b2 = await run(s.rb, 'builder')
      if (b2 && b2 !== 'done') return { stopped: s.rb, status: b2 }
      v = await run(s.rj, 'judge')
    }
    if (v === 'reject' || v === 'refused') return { stopped: s.j, status: v }
  }
}
if (A.converge) await run(A.converge, 'reviewer')
return { done: true }
