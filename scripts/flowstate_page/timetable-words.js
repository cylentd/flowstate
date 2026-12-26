// Every word the Timetable shows, and how it writes a time. No logic about the ledger here.
(function () {
  'use strict'
  const MINUTE = 60, HOUR = 60 * MINUTE, DAY = 24 * HOUR // seconds, like the feed
  const count = (n, one, many) => `${n} ${n === 1 ? one : many}`

  const BANDS = {
    owner: 'Waiting on you', stuck: 'Stuck', queued: 'Queued', progress: 'In progress', worker: 'With a worker',
    landed: 'Landed',
  }
  const REASONS = { blocked: 'Blocked', silent: 'Silent', 'no-owner': 'No owner', answered: 'Answered' }
  const STAGES = { build: 'Build worker', review: 'Review worker', qa: 'QA worker', design: 'Design worker', '': 'Worker' }

  const at = seconds => new Date(seconds * 1000)
  const time = seconds => at(seconds).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  const zone = seconds => new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' }).formatToParts(at(seconds))
    .find(part => part.type === 'timeZoneName').value
  // The hour a clock change repeats reads the same twice, so only then the time names its zone.
  const clock = seconds => [-HOUR, HOUR].some(shift => time(seconds + shift) === time(seconds))
    ? `${time(seconds)} ${zone(seconds)}` : time(seconds)
  // The weekday only when the time is not today.
  const moment = (seconds, now) => at(seconds).toDateString() === at(now).toDateString() ? clock(seconds)
    : `${at(seconds).toLocaleDateString('en-GB', { weekday: 'short' })} ${clock(seconds)}`
  function span(seconds) {
    const whole = window.Looks.ageParts(seconds / HOUR)
    return whole ? whole.join('') : `${Math.max(0, Math.round(seconds / MINUTE))}m`
  }

  // now: the viewer's clock, not the snapshot's, so a window that has ended since is not shown as open.
  function quota(reading, now, freshFor) {
    const open = (reading?.windows || []).filter(([left, reset]) => left !== null && (reset === null || reset > now))
    if (!open.length) return 'Codex quota unavailable'
    const seen = now - reading.at > freshFor ? ` (seen ${moment(reading.at, now)})` : ''
    return 'Codex ' + open.map(([left, reset]) =>
      `${Math.round(left)}% left${reset ? `, resets ${moment(reset, now)}` : ''}`).join('; ') + seen
  }

  window.Timetable = {
    words: {
      BANDS, REASONS, STAGES, clock, moment, span, quota,
      // The one place an item gets its name: its title, then its number and project.
      label: item => ({ title: item.title || `Item ${item.id}`, place: `#${item.id} ${item.scope}` }),
      // Each sentence with the state whose colour it takes; a sentence about nothing stays plain.
      headline: (waiting, stuck, moving) => [
        waiting ? [`${count(waiting, 'thing waits', 'things wait')} on you.`, 'owner'] : ['Nothing waits on you.', ''],
        stuck ? [`${stuck} stuck.`, 'stuck'] : ['Nothing is stuck.', ''],
        [moving ? `${moving} moving.` : 'Nothing is moving.', '']],
      moreCards: n => `+${n} more waiting`,
      none: 'None',
      counted: {
        owner: n => `${n} waiting`, stuck: n => `${n} stuck`, queued: n => `${n} queued`, progress: n => `${n} in progress`,
        worker: n => `${n} with a worker`, landed: n => `${n} landed`,
      },
      more: { owner: n => `${n} more waiting`, stuck: n => `${n} more stuck` },
      longest: 'longest', inDay: hours => `in ${hours} hours`,
      aside: n => `${count(n, 'item', 'items')} quiet for two days`, asideTitle: 'Quiet for two days',
      gone: 'No longer on the timetable',
      updated: seconds => `Updated ${clock(seconds)}`,
      name: 'Timetable', loading: 'Reading the ledger',
      failedFirst: 'The timetable did not load. Press Refresh.',
      failedLater: seconds => `Refresh failed. Showing ${clock(seconds)}.`,
      trail: { filed: 'Filed', owner: 'Asked', landed: 'Landed', other: 'Last update', here: ', on this PC', running: 'now' },
      answer: 'Answer in Questions', copy: 'Copy a question for the EA', close: 'Close',
      copied: 'Copied. Paste it to the EA.', byHand: 'Copy this by hand: ',
      askAll: 'What is stuck across my projects, which goal does each one hold up, and what should I decide first?',
      askOne: item => `What is holding up #${item.id}${item.title ? ` (${item.title})` : ''} in ${item.scope}, and what happens next?`,
    },
  }
})()
