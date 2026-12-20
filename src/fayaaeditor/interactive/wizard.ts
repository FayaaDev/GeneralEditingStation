export class Cancelled extends Error {}

export interface Backend {
  run(args: string[]): Promise<string>;
  waitForSource(project: string): Promise<void>;
  chat(project: string): Promise<void>;
}

export async function runWizard(prompt: (title: string) => Promise<string>, backend: Backend): Promise<void> {
  try {
    const name = (await prompt('Project name (enter an existing name to reopen)')).trim();
    if (!name) throw new Error('Enter a project name.');
    const projects: {name: string; project: string}[] = JSON.parse(await backend.run(['list', '--json']));
    const saved = projects.find(item => item.name === name);
    const project = saved?.project ?? (await backend.run(['init', name])).trim();
    if (!saved) await backend.waitForSource(project);
    await backend.chat(project);
  } catch (error) {
    if (!(error instanceof Cancelled)) throw error;
  }
}
