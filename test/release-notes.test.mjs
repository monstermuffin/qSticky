import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { analyzeCommits } from '@semantic-release/commit-analyzer';
import { generateNotes } from '@semantic-release/release-notes-generator';

const config = JSON.parse(await readFile(new URL('../.releaserc.json', import.meta.url)));
const [, analyzerConfig] = config.plugins.find(([name]) => name === '@semantic-release/commit-analyzer');
const [, notesConfig] = config.plugins.find(([name]) => name === '@semantic-release/release-notes-generator');
const repositoryUrl = 'https://github.com/monstermuffin/qSticky';

for (const [message, type, version, note] of [
  ['docs: update guide', null],
  ['chore(deps): update tooling', 'patch', '1.0.1'],
  ['fix: stop duplicate requests (#42)', 'patch', '1.0.1', 'stop duplicate requests'],
  ['perf: batch requests', 'patch', '1.0.1', 'batch requests'],
  ['feat: add filtering', 'minor', '1.1.0', 'add filtering'],
  ['refactor!: change configuration\n\nBREAKING CHANGE: use the new configuration format', 'major', '2.0.0', 'use the new configuration format'],
]) {
  test(message.split('\n')[0], async () => {
    const context = {
      cwd: process.cwd(),
      commits: [{ message, hash: '0123456789abcdef'.repeat(2) + '01234567' }],
      logger: { log() {} },
      options: { repositoryUrl },
      lastRelease: { gitTag: 'v1.0.0' },
      nextRelease: { version, gitTag: `v${version}` },
    };

    assert.equal(await analyzeCommits(analyzerConfig, context), type);
    if (type === null) return;

    const notes = await generateNotes(notesConfig, context);
    assert.ok(notes.includes(`${repositoryUrl}/compare/v1.0.0...v${version}`), notes);
    if (note) assert.ok(notes.includes(note), notes);
    if (message.includes('#42')) assert.ok(notes.includes(`${repositoryUrl}/issues/42`), notes);
  });
}
