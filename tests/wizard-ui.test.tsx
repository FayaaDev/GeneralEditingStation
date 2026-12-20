import React from 'react';
import {expect, test} from 'bun:test';
import {render} from 'ink-testing-library';
import {Prompt} from '../src/fayaaeditor/interactive/index';

const tick = () => new Promise(resolve => setTimeout(resolve, 50));
test('Escape cancels; library text preserves spaces', async () => {
  const answers: (string | null)[] = [];
  const view = render(<Prompt title="Path" finish={answer => answers.push(answer)}/>);
  await tick();
  view.stdin.write('/My file.mp4');
  await tick();
  view.stdin.write('\r');
  await tick();
  expect(answers).toEqual(['/My file.mp4']);
  view.stdin.write('\u001B');
  await tick();
  expect(answers.at(-1)).toBeNull();
  // Ink's testing renderer exits on Ctrl+C by default; Escape covers our cancel callback.
  view.unmount();
});
