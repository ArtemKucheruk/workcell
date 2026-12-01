import { chip, muted } from './styles.js'

/** 043: the one set of status labels, in the board's column order (Q9). */
export const LABELS = { backlog: 'Backlog', in_progress: 'In progress', review: 'Review', done: 'Done' }

// Q3: every class written out in full, for Tailwind's scanner. The border sits on filled pills too, so all pills are one height.
const pill = 'inline-flex items-center gap-1 rounded-full border px-2 text-xs/5 font-medium whitespace-nowrap'
const TONE = {
  backlog: 'border-muted text-muted',
  in_progress: 'border-accent text-accent',
  review: 'border-warning text-warning',
  done: 'border-success text-success',
}

/** Q3: a status is an outlined pill in its token; an unknown one shows as it is, muted. */
export function StatusPill({ status }) {
  return <span className={`${pill} ${TONE[status] ?? TONE.backlog}`}>{LABELS[status] ?? status}</span>
}

/** Q1, Q3: the two states that wait on me are filled, with the surface color as text. */
export const WaitingPill = () => <span className={`${pill} border-warning bg-warning text-surface`}>waiting on you</span>
export const EscalatedPill = () => <span className={`${pill} border-danger bg-danger text-surface`}>escalated</span>

/** 056 Q11: the Claude account runs use, on Settings; outlined accent like the other state pills. */
// 097 Q8: the Settings page's marker for the active account, which Auto prefers
export const PreferredPill = () => <span className={`${pill} border-accent text-accent`}>preferred</span>

/**
 * 112 AC20, AC22: a task's module, its name as text; a fact, not a state, so no tone.
 * 145 AC4, Q4: a chip with a tag icon, one neutral look for every module, on the board and the task page alike.
 */
export const ModulePill = ({ name }) => (
  <span className={`${chip} text-fg`} title={`Module: ${name}`}>
    <svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" className="size-3 shrink-0 text-muted">
      <path
        fillRule="evenodd"
        d="M2 2.75A.75.75 0 0 1 2.75 2h4.69a.75.75 0 0 1 .53.22l6.25 6.25a.75.75 0 0 1 0 1.06l-4.69 4.69a.75.75 0 0 1-1.06 0L2.22 7.97A.75.75 0 0 1 2 7.44V2.75ZM5 6.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z"
      />
    </svg>
    <span className="sr-only">Module: </span>
    {name}
  </span>
)

/** 057: the Context page's first card, which can't be moved or deleted; a fact, not a state, so muted. */
export const PinnedPill = () => <span className={`${pill} border-muted text-muted`}>Pinned</span>

/** Q4: a kind of In progress, so accent. The dot pulses only when the system allows motion. */
export function RunningBadge() {
  return (
    <span className={`${pill} border-accent text-accent`}>
      <span aria-hidden="true" className="motion-safe:animate-pulse">●</span>
      {' running'}
    </span>
  )
}

// 103 Q6: an ended run's outlined pill, its word as the label
const RUN_TONE = { succeeded: 'border-success text-success', failed: 'border-danger text-danger', stopped: 'border-muted text-muted' }

/** 103 Q6: a run's status; running is RunningBadge, an unknown status shows as it is, muted. */
export function RunStatusPill({ status }) {
  if (status === 'running') return <RunningBadge />
  return <span className={`${pill} ${RUN_TONE[status] ?? RUN_TONE.stopped}`}>{status}</span>
}

/** Q6: human_review and escalated as their pills, any other stage as muted text, null as nothing. */
export function Stage({ stage }) {
  if (stage === 'human_review') return <WaitingPill />
  if (stage === 'escalated') return <EscalatedPill />
  return stage ? <span className={muted}>{stage}</span> : null
}

/** Q6: the status pill, then the stage; replaces 023's StatusLine on the task and review headers and the dashboard. */
export function TaskState({ task }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <StatusPill status={task.status} />
      {task.stage && ' '}
      <Stage stage={task.stage} />
    </span>
  )
}
