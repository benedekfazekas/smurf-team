import { spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { createInterface } from "node:readline";

export async function readCatalog() {
    // Keep the catalog-only ACP session outside the project without changing CLI settings.
    const cwd = tmpdir();
    const child = spawn("copilot", ["--acp"], {
        cwd,
        stdio: ["pipe", "pipe", "ignore"],
    });
    child.on("error", () => {});
    child.stdin.on("error", () => {});
    const closed = new Promise(resolve => child.once("close", resolve));
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
    const timeout = setTimeout(() => child.kill("SIGKILL"), 15000);
    const send = (id, method, params) =>
        child.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`);

    try {
        send(1, "initialize", {
            protocolVersion: 1,
            clientCapabilities: { _meta: { "github.com/copilot": { interactive: true } } },
        });
        for await (const line of lines) {
            const { id, error, result } = JSON.parse(line);
            if (id !== 1 && id !== 2) continue;
            if (error) throw new Error("ACP rejected the catalog session");
            if (id === 1) send(2, "session/new", { cwd, mcpServers: [] });
            else return result?.models?.availableModels;
        }
        throw new Error("ACP catalog request did not complete");
    } finally {
        lines.close();
        child.kill();
        await closed;
        clearTimeout(timeout);
    }
}
