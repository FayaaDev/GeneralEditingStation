import React from 'react';
import {Box, Text, render, useInput} from 'ink';
import {TextInput} from '@inkjs/ui';
import {readdirSync, statSync} from 'node:fs';
import {isAbsolute, join} from 'node:path';
import {Cancelled, runWizard, type Backend} from './wizard';

export function Prompt({title, finish}: {
  title: string;
  finish: (value: string | null) => void;
}) {
  useInput((input, key) => {
    if ((key.ctrl && input === 'c') || key.escape) finish(null);
  });
  return <Box flexDirection="column" paddingY={1}>
    <Text bold color="cyan">{title}</Text>
    <TextInput onSubmit={finish}/>
    <Text dimColor>Enter to open · Esc / Ctrl+C to cancel</Text>
  </Box>;
}

async function prompt(title: string) {
  let finish!: (value: string | null) => void;
  const answer = new Promise<string | null>(resolve => { finish = resolve; });
  const instance = render(<Prompt {...{title, finish}}/>,
    {exitOnCtrlC: false});
  let value: string | null;
  try { value = await answer; }
  finally {
    instance.unmount();
    await instance.waitUntilExit();
    instance.cleanup();
    if (process.stdin.isTTY) process.stdin.setRawMode(false);
  }
  if (value === null) throw new Cancelled();
  return value;
}

export function pythonBackend(python: string, root: string): Backend {
  if (!isAbsolute(python) || !isAbsolute(root))
    throw new Error('TIKTOK_PYTHON and TIKTOK_ROOT must be absolute paths supplied by the launcher.');
  async function execute(argv: string[], interactive = false): Promise<string> {
    const child = Bun.spawn(argv, {
      cwd: root, env: process.env,
      stdin: interactive ? 'inherit' : 'ignore',
      stdout: interactive ? 'inherit' : 'pipe',
      stderr: interactive ? 'inherit' : 'pipe',
    });
    const [code, stdout, stderr] = await Promise.all([
      child.exited,
      interactive ? '' : new Response(child.stdout).text(),
      interactive ? '' : new Response(child.stderr).text(),
    ]);
    if (code === 130 || child.signalCode === 'SIGINT') throw new Cancelled();
    if (code !== 0) throw new Error(`${argv[0]} exited ${code}${stderr ? `\n${stderr.trim()}` : ''}`);
    return stdout;
  }
  return {
    run: args => execute([python, '-m', 'fayaaeditor.cli', ...args]),
    waitForSource: async project => {
      const intake = join(project, 'source');
      console.log(`Drop a recording, narration, or text file (.txt or .md) into ${intake}`);
      let previous = '';
      for (;;) {
        const files = readdirSync(intake, {withFileTypes: true})
          .filter(entry => entry.isFile() && !entry.name.startsWith('.') &&
            /\.(mp4|mov|mkv|webm|wav|mp3|m4a|aac|flac|txt|md)$/i.test(entry.name))
          .map(({name}) => {
            const file = statSync(join(intake, name), {throwIfNoEntry: false});
            return file?.isFile() && file.size ? [name, file.size, file.mtimeMs] : null;
          })
          .filter(file => file !== null);
        // Wait for a stable snapshot so Finder has time to finish copying.
        const current = files.length ? JSON.stringify(files.sort()) : '';
        if (current && current === previous) return;
        previous = current;
        await Bun.sleep(1000);
      }
    },
    chat: async project => {
      const workflow = join(root, 'docs', 'WORKFLOW.md');
      const instructions = `Read ${workflow}. Inspect the project's source and saved work, then propose a timestamped editing strategy. Wait for explicit approval in chat before production. Use tiktok commands to carry the approved edit through review.`;
      await execute(['opencode', project, '--prompt', instructions], true);
    },
  };
}

if (import.meta.main) {
  try {
    if (!process.stdin.isTTY || !process.stdout.isTTY)
      throw new Error('The wizard needs an interactive terminal. Use tiktok init NAME for scripted creation.');
    await runWizard(prompt, pythonBackend(process.env.TIKTOK_PYTHON ?? '', process.env.TIKTOK_ROOT ?? ''));
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    process.exitCode = 1;
  }
}
