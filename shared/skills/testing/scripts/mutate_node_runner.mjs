// `node --test <files>` for a file list too long for a Windows command line: the list arrives on stdin as JSON.
// The `--import` preloads on this process are inherited by each test file's process. See mutate_node.py.
import { pipeline } from 'node:stream/promises';
import { run } from 'node:test';
import { spec } from 'node:test/reporters';

// The exit codes mutate_node.py reads. Any other one means the tests were not run to the end.
const PASSED_EXIT = 80;
const FAILED_EXIT = 81;
const TRANSPORT_EXIT = 86; // the list never arrived, so no test ran

async function readFiles() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const files = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  if (!Array.isArray(files) || files.length === 0) throw new Error('expected a non-empty JSON array of files');
  return files;
}

let files;
try {
  files = await readFiles();
} catch (error) {
  console.error(`mutate_node_runner: ${error.message}`);
  process.exit(TRANSPORT_EXIT);
}

// `concurrency: true` is what the `--test` command line does; run() alone takes one file at a time.
const results = run({ files, concurrency: true });
let failed = false;
results.on('test:fail', (event) => {
  if (!event.todo) failed = true;
});
await pipeline(results.compose(spec), process.stdout, { end: false });
process.exitCode = failed ? FAILED_EXIT : PASSED_EXIT;
