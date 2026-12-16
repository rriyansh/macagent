'use strict';

const TASKS = Object.freeze({
  note: Object.freeze({next: 'Ready for review', guide: 'Preview changing the title of the demo note. No real note is opened or modified.'}),
  priority: Object.freeze({next: 'High', guide: 'Preview replacing Normal priority with High on a fake item.'}),
  layout: Object.freeze({next: 'Compact', guide: 'Preview a different layout setting for the mock list displayed on this page.'}),
});

const START = Object.freeze({note: 'Untitled', priority: 'Normal', layout: 'Comfortable'});
const STATUS = Object.freeze({
  guide: 'No request sent. Show the proposed change when ready.',
  preview: 'Waiting for your decision. The mock data has not changed.',
  running: 'You approved one simulated change. Stop it before it completes if you change your mind.',
  denied: 'Denied. The mock data is unchanged.',
  stopped: 'Stopped before applying. The mock data is unchanged.',
  done: 'Simulation completed. Only the mock data on this page changed.',
});

function initialState() {
  return {task: 'note', phase: 'guide', values: {...START}, run: 0};
}

function transition(state, action) {
  switch (action.type) {
    case 'select':
      if (state.phase === 'running' || !Object.hasOwn(TASKS, action.task)) return state;
      return {...state, phase: 'guide', task: action.task};
    case 'preview':
      if (state.phase === 'running' || state.phase === 'preview' || state.values[state.task] === TASKS[state.task].next) return state;
      return {...state, phase: 'preview'};
    case 'approve':
      return state.phase === 'preview' ? {...state, phase: 'running', run: state.run + 1} : state;
    case 'deny':
      return state.phase === 'preview' ? {...state, phase: 'denied'} : state;
    case 'stop':
      return state.phase === 'running' ? {...state, phase: 'stopped'} : state;
    case 'complete':
      if (state.phase !== 'running' || action.run !== state.run) return state;
      return {...state, phase: 'done', values: {...state.values, [state.task]: TASKS[state.task].next}};
    case 'reset':
      return {...initialState(), run: state.run};
    default:
      return state;
  }
}

function bindPractice(doc) {
  const nodes = Object.fromEntries([
    'task', 'guide', 'proposal', 'current', 'proposed', 'preview', 'approve',
    'deny', 'stop', 'reset', 'status', 'note', 'priority', 'layout',
  ].map(id => [id, doc.getElementById(id)]));
  let state = initialState();
  let timer = null;

  function render() {
    const task = TASKS[state.task];
    const finishedTask = state.values[state.task] === task.next;
    nodes.task.value = state.task;
    nodes.task.disabled = state.phase === 'running';
    nodes.guide.textContent = task.guide;
    nodes.proposal.hidden = !['preview', 'running'].includes(state.phase);
    nodes.current.textContent = state.values[state.task];
    nodes.proposed.textContent = task.next;
    nodes.preview.hidden = ['preview', 'running'].includes(state.phase);
    nodes.preview.disabled = finishedTask;
    nodes.approve.hidden = nodes.deny.hidden = state.phase !== 'preview';
    nodes.stop.hidden = state.phase !== 'running';
    nodes.status.textContent = state.phase === 'guide' && finishedTask
      ? 'This task is already applied. Pick another task or reset the mock data.'
      : STATUS[state.phase];
    for (const id of Object.keys(START)) nodes[id].textContent = state.values[id];
  }

  function dispatch(action) {
    const next = transition(state, action);
    if (next === state) return;
    const previous = state.phase;
    const stoppedControlHadFocus = doc.activeElement === nodes.stop;
    state = next;
    if (state.phase === 'running' && previous !== 'running') {
      const run = state.run;
      timer = setTimeout(() => dispatch({type: 'complete', run}), 1200);
    } else if (previous === 'running' && state.phase !== 'running') {
      clearTimeout(timer);
      timer = null;
    }
    render();
    if (action.type === 'preview') nodes.approve.focus();
    if (action.type === 'approve') nodes.stop.focus();
    if (action.type === 'deny' || action.type === 'stop') nodes.preview.focus();
    if (previous === 'running' && action.type === 'complete' && stoppedControlHadFocus) nodes.task.focus();
  }

  nodes.task.addEventListener('change', () => dispatch({type: 'select', task: nodes.task.value}));
  for (const type of ['preview', 'approve', 'deny', 'stop', 'reset']) {
    nodes[type].addEventListener('click', () => dispatch({type}));
  }
  render();
}

if (typeof document !== 'undefined') bindPractice(document);
if (typeof module !== 'undefined') module.exports = {initialState, transition};
