import {expect, spyOn, test} from 'bun:test';
import {mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {Cancelled, runWizard, type Backend} from '../src/fayaaeditor/interactive/wizard';
import {pythonBackend} from '../src/fayaaeditor/interactive/index';

function harness(name: string | null) {
  const calls: string[][] = [];
  const prompts: string[] = [];
  const backend: Backend = {
    run: async args => {
      calls.push(args);
      if (args[0] === 'list') return JSON.stringify([{name: 'saved', project: '/projects/saved'}]);
      if (args[0] === 'init') return '/projects/new\n';
      throw new Error(`Unexpected command: ${args.join(' ')}`);
    },
    waitForSource: async project => { calls.push(['waitForSource', project]); },
    chat: async project => { calls.push(['chat', project]); },
  };
  const prompt = async (title: string) => {
    prompts.push(title);
    if (name === null) throw new Cancelled();
    return name;
  };
  return {calls, prompts, backend, prompt};
}

test('new project waits for a source before opening chat', async () => {
  const h = harness('new');
  await runWizard(h.prompt, h.backend);
  expect(h.calls).toEqual([
    ['list', '--json'], ['init', 'new'], ['waitForSource', '/projects/new'], ['chat', '/projects/new'],
  ]);
  expect(h.prompts).toEqual(['Project name (enter an existing name to reopen)']);
});

test('existing project goes straight to chat and exits when chat closes', async () => {
  const h = harness('saved');
  await runWizard(h.prompt, h.backend);
  expect(h.calls).toEqual([['list', '--json'], ['chat', '/projects/saved']]);
  expect(h.prompts).toHaveLength(1);
});

test('cancel has no writes', async () => {
  const h = harness(null);
  await runWizard(h.prompt, h.backend);
  expect(h.calls).toEqual([]);
});

test('chat failure is reported without retrying or prompting again', async () => {
  const h = harness('saved');
  h.backend.chat = async () => { throw new Error('agent exited 7'); };
  await expect(runWizard(h.prompt, h.backend)).rejects.toThrow('agent exited 7');
  expect(h.prompts).toHaveLength(1);
});

test('backend enforces launcher paths and reports a real failed child', async () => {
  expect(() => pythonBackend('python', '/root')).toThrow('absolute');
  await expect(pythonBackend('/usr/bin/false', '/').run(['list', '--json'])).rejects.toThrow('exited 1');
});

test('intake ignores hidden files and opens once a text source is ready', async () => {
  const project = await mkdtemp(join(tmpdir(), 'tiktok-intake-'));
  const intake = join(project, 'source');
  try {
    await mkdir(intake);
    await writeFile(join(intake, '.draft.md'), 'Temporary file');
    let ready = false;
    const waiting = pythonBackend('/usr/bin/python3', '/workspace')
      .waitForSource(project).then(() => { ready = true; });
    await Bun.sleep(1100);
    const ignoredHiddenFile = !ready;
    await writeFile(join(intake, 'video brief.MD'), 'A screen tour');
    await waiting;
    expect(ignoredHiddenFile).toBe(true);
  } finally {
    await rm(project, {recursive: true, force: true});
  }
});

test('OpenCode gets editing instructions for the project chat', async () => {
  const spawn = spyOn(Bun, 'spawn').mockReturnValue({exited: Promise.resolve(0)} as ReturnType<typeof Bun.spawn>);
  try {
    const project = '/workspace/projects/new';
    await pythonBackend('/usr/bin/python3', '/workspace').chat(project);
    expect(spawn).toHaveBeenCalledTimes(1);
    expect(spawn).toHaveBeenCalledWith(
      ['opencode', project, '--prompt', expect.stringContaining('/workspace/docs/WORKFLOW.md')],
      expect.objectContaining({stdin: 'inherit', stdout: 'inherit', stderr: 'inherit'}),
    );
    const [argv] = spawn.mock.calls[0];
    const instructions = (argv as string[])[3];
    expect(instructions).toContain('explicit approval in chat before production');
    expect(instructions).toContain('Use tiktok commands');
  } finally {
    spawn.mockRestore();
  }
});
