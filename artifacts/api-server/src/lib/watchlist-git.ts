import { execFile } from "child_process";
import path from "path";
import { promisify } from "util";
import { fileURLToPath } from "url";

const execFileAsync = promisify(execFile);

const REPO_ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../../..",
);

export const WATCHLIST_GIT_PATH = "etf-monitor/data/watchlist.json";

export interface WatchlistCommitResult {
  committed: boolean;
  commitHash?: string;
  message: string;
}

export class WatchlistGitError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WatchlistGitError";
  }
}

async function runGit(args: string[]): Promise<string> {
  try {
    const { stdout } = await execFileAsync("git", args, {
      cwd: REPO_ROOT,
      encoding: "utf-8",
    });
    return stdout.trim();
  } catch (error) {
    const stderr =
      error instanceof Error && "stderr" in error
        ? String((error as NodeJS.ErrnoException & { stderr?: string }).stderr ?? "")
        : "";
    throw new WatchlistGitError(stderr.trim() || "Git 指令執行失敗");
  }
}

async function hasStagedWatchlistChanges(): Promise<boolean> {
  try {
    await execFileAsync(
      "git",
      ["diff", "--cached", "--quiet", "--", WATCHLIST_GIT_PATH],
      { cwd: REPO_ROOT },
    );
    return false;
  } catch {
    return true;
  }
}

export async function commitWatchlist(): Promise<WatchlistCommitResult> {
  await runGit(["rev-parse", "--is-inside-work-tree"]);
  await runGit(["add", "--", WATCHLIST_GIT_PATH]);

  if (!(await hasStagedWatchlistChanges())) {
    return {
      committed: false,
      message: "沒有需要提交的變更",
    };
  }

  const commitMessage = `chore: update watchlist ${new Date().toISOString().slice(0, 10)}`;
  await runGit(["commit", "-m", commitMessage, "--", WATCHLIST_GIT_PATH]);
  const commitHash = await runGit(["rev-parse", "--short", "HEAD"]);

  return {
    committed: true,
    commitHash,
    message: commitMessage,
  };
}
