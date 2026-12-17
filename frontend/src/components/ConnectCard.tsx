import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { KeyRound } from "lucide-react";
import { api } from "@/lib/api";
import { Button, Card, Input, Notice } from "./ui";

/** First-run connection: stores the token in the OS credential store via the backend. */
export function ConnectCard() {
  const [token, setToken] = useState("");
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.put<{ login: string }>("/credentials/github_token", { value: token }),
    onSuccess: () => {
      setToken("");
      qc.invalidateQueries();
    },
  });
  return (
    <Card className="max-w-2xl mx-auto mt-8 p-6">
      <div className="flex items-center gap-2 mb-1">
        <KeyRound className="size-5 text-accent" />
        <h2 className="text-lg font-semibold">Connect your GitHub account</h2>
      </div>
      <p className="text-sm text-muted mb-4">
        GitHub Intelligence runs entirely on this computer. Create a token, paste it below and the first scan starts automatically.
      </p>
      <ol className="text-sm space-y-1.5 list-decimal pl-5 mb-4">
        <li>
          Open{" "}
          <a className="text-accent hover:underline" href="https://github.com/settings/tokens/new?scopes=repo,read:user,read:org&description=GitHub%20Intelligence%20(local)" target="_blank" rel="noreferrer">
            GitHub → Settings → Tokens (classic)
          </a>{" "}
          with scopes <code className="text-sm bg-surface-2 px-1 rounded">repo</code>, <code className="text-sm bg-surface-2 px-1 rounded">read:user</code>, <code className="text-sm bg-surface-2 px-1 rounded">read:org</code>.
        </li>
        <li>
          Or use a fine-grained token with read access to <em>Metadata, Contents, Issues, Pull requests</em> and write access to <em>Issues</em> only if you want automatic issue creation.
        </li>
      </ol>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (token.trim()) save.mutate();
        }}
      >
        <Input type="password" autoComplete="off" placeholder="ghp_… or github_pat_…" value={token} onChange={(e) => setToken(e.target.value)} aria-label="GitHub token" />
        <Button variant="primary" type="submit" loading={save.isPending} disabled={!token.trim()}>Connect</Button>
      </form>
      {save.isError && <p className="text-sm text-critical mt-2">{(save.error as Error).message}</p>}
      <div className="mt-4">
        <Notice>
          The token is stored in your operating system's credential manager, never in the browser or the database, and is never sent anywhere except api.github.com.
          You can also set <code className="text-sm">GITHUB_TOKEN</code> in <code className="text-sm">backend/.env</code>.
        </Notice>
      </div>
    </Card>
  );
}
