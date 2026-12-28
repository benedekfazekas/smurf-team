import { joinSession } from "@microsoft/copilot-sdk/extension";
import { readCatalog } from "./acp.mjs";
import { applyDefaults } from "./policy.mjs";

const session = await joinSession();
await applyDefaults(session, readCatalog);
