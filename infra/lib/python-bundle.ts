import { execFileSync } from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as cdk from 'aws-cdk-lib/core';

const APP_DIRS = ['handlers', 'kohracall'];

/**
 * Bundles the Python backend locally without Docker.
 *
 * The Lambda runtime is Linux x86_64, so dependencies are installed for
 * CPython 3.12 on x86_64-unknown-linux-gnu using uv's platform-aware resolver.
 * This keeps `npx cdk synth`/`deploy` working on machines without a Docker daemon;
 * CDK falls back to Docker bundling when this returns false.
 */
export function pythonLocalBundling(entryDir: string): cdk.ILocalBundling {
  return {
    tryBundle(outputDir: string): boolean {
      const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'kohracall-bundle-'));
      try {
        for (const dir of APP_DIRS) {
          const source = path.join(entryDir, dir);
          const target = path.join(outputDir, dir);
          fs.cpSync(source, target, {
            recursive: true,
            filter: (src) => {
              const base = path.basename(src);
              return base !== '__pycache__' && base !== '.pytest_cache' && !src.endsWith('.pyc');
            },
          });
        }

        const requirements = path.join(tempDir, 'requirements.txt');
        execFileSync(
          'uv',
          ['export', '--frozen', '--no-dev', '--no-emit-project', '--no-hashes', '-o', requirements],
          { cwd: entryDir, stdio: 'pipe' },
        );
        execFileSync(
          'uv',
          [
            'pip',
            'install',
            '-r',
            requirements,
            '--target',
            outputDir,
            '--python-version',
            '3.12',
            '--python-platform',
            'x86_64-unknown-linux-gnu',
            '--no-compile',
            '--quiet',
          ],
          { cwd: entryDir, stdio: 'pipe' },
        );
        return true;
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        console.warn(`Local Python bundling failed (${message}); falling back to Docker bundling.`);
        return false;
      } finally {
        fs.rmSync(tempDir, { recursive: true, force: true });
      }
    },
  };
}
