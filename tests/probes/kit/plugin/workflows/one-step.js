export const meta = { name: 'one-step', description: 'probe: one lean agent', phases: [{ title: 'Run' }] }
phase('Run')
const a = await agent('Run the shell command: echo wf-single', { label: 'one', phase: 'Run', agentType: 'probe:lean' })
return { a }
