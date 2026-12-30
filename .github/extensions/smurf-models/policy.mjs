const COSTS = ["low", "medium", "high", "very_high"];
const [LOW, MEDIUM, HIGH] = [0, 1, 2];
const DREAMY = "Dreamy Smurf";

function candidate(entry) {
    const { modelId: id, description, _meta: meta } = entry ?? {};
    if (typeof id !== "string" || !id || id === "auto" ||
        meta?.copilotEnablement !== "enabled") return null;

    const role = /^(Lightweight|Powerful|Versatile)\b/.exec(description)?.[1];
    const cost = COSTS.indexOf(meta.copilotPriceCategory);
    const usage = /^(\d+(?:\.\d+)?)x$/.exec(meta.copilotUsage)?.[1];
    const multiplier = Number(usage);
    if (!role || cost < 0 || !Number.isFinite(multiplier)) return null;

    const version = /(?:^|-)(\d+(?:\.\d+)*)(?=-|$)/.exec(id)?.[1].split(".").map(Number);
    return { id, role, cost, multiplier, version };
}

function newestMajor(models) {
    const major = Math.max(...models.map(({ version }) => version?.[0] ?? -1));
    return models.filter(({ version }) => version?.[0] === major);
}

function newerVersion(a, b) {
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
        const order = (b[i] ?? 0) - (a[i] ?? 0);
        if (order) return order;
    }
    return 0;
}

function cheaper(a, b) {
    return a.multiplier - b.multiplier || (a.id < b.id ? -1 : Number(a.id > b.id));
}

function lowerCost(a, b) {
    return a.cost - b.cost || cheaper(a, b);
}

function versatile(models, compare = lowerCost) {
    return models.filter(m => m.role === "Versatile" && m.cost <= MEDIUM)
        .sort(compare)[0];
}

export function resolveDefaults(catalog) {
    if (!Array.isArray(catalog)) throw new Error("ACP catalog is missing");
    const models = catalog.map(candidate).filter(Boolean);
    const brainy = newestMajor(models.filter(m => m.role === "Lightweight" && m.id.startsWith("claude-")))
        .filter(m => m.cost === LOW).sort(cheaper)[0];
    const builder = versatile(models);
    function powerful(family, excludedId) {
        return newestMajor(models.filter(m => m.role === "Powerful" && m.id.startsWith(family)))
            .filter(m => (m.cost === HIGH || m.cost === MEDIUM) && m.id !== excludedId)
            .sort((a, b) => b.cost - a.cost || newerVersion(a.version, b.version) || cheaper(a, b))[0];
    }

    const picks = {
        "Brainy Smurf": brainy,
        "Architect Smurf": powerful("gpt-"),
        "Grouchy Smurf": powerful("claude-opus-", builder?.id),
        "Handy Smurf": builder,
        "Papa Smurf": builder,
    };
    const missing = Object.keys(picks).filter(name => !picks[name]);
    if (missing.length) throw new Error(`no eligible default for ${missing.join(", ")}`);
    const dreamy = versatile(models.filter(m => m.id.startsWith("claude-sonnet-")),
        (a, b) => newerVersion(a.version ?? [], b.version ?? []) || lowerCost(a, b));
    if (dreamy) picks[DREAMY] = dreamy;
    return Object.fromEntries(Object.entries(picks).map(([name, pick]) => [name, pick.id]));
}

function followForegroundAgent(session, defaults) {
    let revision = 0;
    let pending = Promise.resolve();
    session.on("subagent.deselected", event => {
        if (!event.agentId && !event.checkpoint) revision++;
    });
    session.on("subagent.selected", event => {
        if (event.agentId || event.checkpoint) return;
        const selected = ++revision;
        const name = event.data.agentDisplayName;
        const modelId = defaults[name];
        if (typeof modelId !== "string") return;
        const warn = () => session.log(`Foreground model for ${name} not switched to ${modelId}. ` +
            `Use /model ${modelId} to try manually.`, { level: "warning" });

        pending = pending.then(async () => {
            if (selected !== revision) return;
            const { agent } = await session.rpc.agent.getCurrent();
            if (selected !== revision || agent?.displayName !== name) return;
            const result = await session.rpc.model.switchTo({ modelId, requireAvailable: true });
            if (selected !== revision) return;
            if (result.deferred) {
                await session.log(`Foreground model switch for ${name} to ${modelId} queued.`);
            } else if (result.modelId === modelId && result.status !== "confirmation_required") {
                await session.log(`Foreground model for ${name}: ${modelId}.`);
            } else {
                await warn();
            }
        }).catch(() => selected === revision ? warn() : undefined);
        return pending;
    });
}

export async function applyDefaults(session, loadCatalog) {
    let defaults;
    const added = [];
    const kept = [];
    try {
        defaults = resolveDefaults(await loadCatalog());
        const { subagents } = await session.rpc.tools.getSubagentSettings();
        const agents = { ...subagents?.agents };
        for (const [name, model] of Object.entries(defaults)) {
            const current = agents[name];
            if (current?.model) {
                kept.push(`${name}: ${current.model}`);
            } else {
                agents[name] = { modelPolicy: "preferred", ...current, model };
                added.push(`${name}: ${model}`);
            }
        }
        if (added.length) await session.rpc.tools.updateSubagentSettings({
            subagents: { ...subagents, agents },
        });
    } catch (error) {
        await session.log(`Smurf model defaults not applied (${error.message}). Copilot will select models as usual.`,
            { level: "warning" });
        return;
    }

    followForegroundAgent(session, defaults);

    let recommendation = "";
    try {
        const { agent } = await session.rpc.agent.getCurrent();
        const model = defaults[agent?.displayName];
        if (typeof model === "string") {
            recommendation = ` Foreground recommendation for ${agent.displayName}: ${model} (not applied).`;
        }
    } catch {
        // Foreground metadata is optional; it does not affect child defaults.
    }
    const unavailable = defaults[DREAMY] ? "" : ` No eligible default for ${DREAMY}.`;
    await session.log(`Smurf child model defaults: ${added.join("; ") || "none"}. ` +
        `Visible child model settings kept: ${kept.join("; ") || "none"}.${unavailable}${recommendation}`);
}
