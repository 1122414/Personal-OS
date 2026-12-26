import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { destination, fromHash, taskLink, ungrouped } from '../../src/desk/routes.js'

test('historic links, task alerts and learning citations resolve inside the workbench', () => {
  for (const name of ['records','learning','intelligence','history','traces','assistant','state','sources']) {
    assert.deepEqual(fromHash('#' + name + '/id-42'), { view: 'library', tool: name, focus: 'id-42' })
  }
  for (const tool of ['tasks','review']) {
    assert.deepEqual(destination(tool, 'id-42'), { view: 'queue', tool, focus: 'id-42' })
  }
  for (const page of ['projects','todos','settings']) {
    assert.deepEqual(destination(page, 'selected'), { view: page, focus: 'selected' })
  }
  assert.deepEqual(fromHash('#learning/topic-1/message-2'), { view: 'library', tool: 'learning', focus: 'topic-1', anchor: 'message-2' })
  assert.equal(fromHash('#learning/topic-1/%bad').anchor, undefined)
  assert.equal(fromHash('#tasks/%2e%2e').focus, '!')
  assert.deepEqual(fromHash('#today'), { view: 'todos', tool: 'day', focus: '' })
  for (const link of ['#home','#legacy','#__proto__','#https://example.invalid','']) {
    assert.deepEqual(fromHash(link), { view: 'work', focus: '' })
  }
  assert.deepEqual(fromHash('#desk/id-42'), { view: 'work', focus: 'id-42' })
})

test('manual dispatch never acquires control of an individual team member or its output', () => {
  const source = {
    tasks: [{ id: 'solo' }, { id: 'member', mission_id: 'team' }],
    agent_runs: [{ task_id: 'solo' }, { task_id: 'member' }, { mission_id: 'team' }],
    artifacts: [{ task_id: 'solo' }, { task_id: 'member' }],
    missions: [{ id: 'team' }], records: [{ id: 'note' }],
  }
  const manual = ungrouped(source)
  assert.deepEqual(manual.tasks, [{ id: 'solo' }])
  assert.deepEqual(manual.agent_runs, [{ task_id: 'solo' }])
  assert.deepEqual(manual.artifacts, [{ task_id: 'solo' }])
  assert.equal(source.tasks.length, 2)
  assert.equal(manual.missions, source.missions)
  assert.equal(manual.records, source.records)
})

test('one desktop entry point, including notifications, with no website handoff or alternate shell', () => {
  const read = name => readFileSync(new URL('../../' + name, import.meta.url), 'utf8')
  assert.match(read('src/App.jsx'), /<Desk\b/)
  assert.doesNotMatch(read('src/App.jsx'), /<Sidebar\b|<Home\b|<TodayPlan\b|\.\/pages\/|theme-morning|原有功能/)
  assert.doesNotMatch(read('src/main.jsx'), /themes\.css/)
  assert.doesNotMatch(read('src/desk/Desk.jsx') + read('src/desk/Sections.jsx'), /personal-os-visit|GuestPreview|原有功能/)
  assert.doesNotMatch(read('scripts/build-macos-app.sh') + read('desktop/Info.plist'), /CFBundleURLTypes|CFBundleURLSchemes/)
  const swift = read('desktop/PersonalOSApp.swift')
  assert.match(swift, /location\.hash = 'desk\//)
  assert.doesNotMatch(swift, /HouseInvitation|personal-os-visit|location\.hash = 'tasks\//)
})


test('late state resolves only the current deep link and respects the notification destination', () => {
  const index = { tasks: new Map(), missions: new Map() }
  const link = { focus: 'new-writer', page: 'tasks' }
  assert.equal(taskLink(link, link.focus, index), null)
  const mission = { id: 'new-mission' }
  index.tasks.set(link.focus, { id: link.focus, mission })
  index.missions.set(mission.id, mission)
  assert.deepEqual(taskLink(link, link.focus, index), { mission })
  assert.deepEqual(taskLink({ ...link, session: true }, link.focus, index), { session: link.focus })
  assert.deepEqual(taskLink({ focus: mission.id }, mission.id, index), { mission })
  assert.equal(taskLink(link, 'selected-by-user', index), null)
  assert.equal(taskLink(link, null, index), null)
  assert.equal(taskLink({ focus: '!' }, '!', index), null)
})
