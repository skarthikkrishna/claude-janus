export const meta = { name: 'slice', description: 'janus slice', phases: [{ title: 'Build' }] }
// Args are janus's, rebuilt from its ledger (16.2): step "<task>.<n>", "=" first when its
// builder is done, "-" last when its judge is. A prompt is its token and nothing else; a
// status read here is untrusted, janus decides at `janus order`.
const A = typeof args === 'string' ? JSON.parse(args) : (args || {})
const said = (r) => { const m = /STATUS\s+([a-z_]+)/i.exec(String(r || '')); return m ? m[1].toLowerCase() : null }
const run = async (tok, type, model) => said(await agent(tok, Object.assign({ label: tok, phase: 'Build', agentType: 'janus:' + type }, model ? { model } : {})))
phase('Build')
for (const st of A.steps || []) {
  const [tid, n] = st.replace(/^=|-$/g, '').split('.'), t = A.scope + '.' + tid, k = Number(n)
  if (!st.startsWith('=')) {
    const b = await run(t + '.b' + k, 'builder')
    if (b && b !== 'done') return { stopped: t + '.b' + k, status: b }
  }
  if (A.judge && !st.endsWith('-')) {
    let v = await run(t + '.j' + k, 'judge')
    if (v === 'reject') {
      const b2 = await run(t + '.b' + (k + 1), 'builder')
      if (b2 && b2 !== 'done') return { stopped: t + '.b' + (k + 1), status: b2 }
      v = await run(t + '.j' + (k + 1), 'judge')
    }
    if (v === 'reject' || v === 'refused') return { stopped: t + '.j' + k, status: v }
  }
}
if (A.converge) await run(A.scope + '.' + A.converge, 'reviewer', A.economy)
return { done: true }
