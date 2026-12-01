import { useState } from 'react'

/** 132 Q3: the first letter of the first two words, uppercased: `Ana Lee` → `AL`, `ana` → `A`. */
export const initials = (name) =>
  name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => [...word][0] ?? '')
    .join('')
    .toUpperCase()

/**
 * 132 AC16–AC19: a Plane assignee's small round avatar, or their initials with no URL or once the image fails to
 * load. The URL is untrusted and hotlinked from Plane (ponytail: not cached), so no referrer goes with it. The
 * wrapper carries the name: `Assigned to <name>` and a tooltip, so it is never image-only. `decorative` hides it
 * from assistive tech where the name is written beside it (the task page). Nothing without a name.
 */
export function Avatar({ name, url, decorative = false }) {
  const [failed, setFailed] = useState(null) // the URL that failed, so a new URL gets its own try
  if (!name) return null
  const label = decorative ? { 'aria-hidden': true } : { role: 'img', 'aria-label': `Assigned to ${name}` }
  return (
    <span
      {...label}
      title={name}
      data-avatar
      className="inline-flex h-6 w-6 shrink-0 items-center justify-center overflow-hidden rounded-full border border-line bg-raised text-[0.625rem] font-semibold text-muted"
    >
      {url && failed !== url ? (
        <img
          src={url}
          alt=""
          referrerPolicy="no-referrer"
          loading="lazy"
          onError={() => setFailed(url)}
          className="h-full w-full object-cover"
        />
      ) : (
        initials(name)
      )}
    </span>
  )
}
