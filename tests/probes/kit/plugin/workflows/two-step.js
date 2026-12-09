export const meta = { name: 'two-step', description: 'probe: two lean agents in sequence', phases: [{ title: 'Run' }] }
phase('Run')
const tag = (typeof args === 'string' && args) || (args && args.tag) || 'wf'
const a = await agent(`Run the shell command: echo ${tag}-one`, { label: 'one', phase: 'Run', agentType: 'probe:lean' })
const b = await agent(`Run the shell command: echo ${tag}-two`, { label: 'two', phase: 'Run', agentType: 'probe:lean', effort: 'low' })
return { a, b }
