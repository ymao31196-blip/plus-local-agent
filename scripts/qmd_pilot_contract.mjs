/** Reviewed QMD 2.8.3 pilot config and CLI argument contract. */
import { lstatSync, readFileSync, realpathSync, statSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";

function samePath(left, right) {
  const norm = p => process.platform === "win32" ? path.normalize(p).toLowerCase() : path.normalize(p);
  return norm(left) === norm(right);
}

function lstatIfPresent(p) {
  try { return lstatSync(p); }
  catch (error) { if (error?.code === "ENOENT") return null; throw error; }
}

export function validatePilotConfig(pilot, approvedHashes) {
  // QMD checks index.yaml BEFORE index.yml; a shadow file would bypass the
  // reviewed hash. Reject reparse/redirected config and SQLite storage paths.
  const configDir = path.join(pilot, ".qmd");
  const config = path.join(configDir, "index.yml");
  const db = path.join(configDir, "index.sqlite");
  for (const p of [pilot, configDir, config]) {
    if (!samePath(realpathSync.native(p), p)) throw new Error("Pilot workspace/config was relocated or linked");
  }
  if (lstatIfPresent(path.join(configDir, "index.yaml"))) throw new Error("Unreviewed index.yaml shadows approved index.yml");
  if (!statSync(config).isFile()) throw new Error("Pilot config must be a regular file");
  for (const p of [db, db + "-wal", db + "-shm", db + "-journal"]) {
    const meta = lstatIfPresent(p);
    if (meta && (meta.isSymbolicLink() || !meta.isFile() || !samePath(realpathSync.native(p), p)))
      throw new Error("Pilot index storage was relocated or linked");
  }
  const content = readFileSync(config);
  if (content.byteLength > 65536 || !approvedHashes.has(createHash("sha256").update(content).digest("hex"))) {
    throw new Error("Pilot QMD config changed: refuse unreviewed hooks/paths");
  }
}

export function buildPilotArgs(cli, action, query) {
  if (!["update", "status", "search"].includes(action)) throw new Error("Unsupported action");
  if (action !== "search") {
    if (query !== undefined) throw new Error("Query is only valid for search");
    return [cli, action];
  }
  if (typeof query !== "string" || !query.trim() || query.length > 120 || query.includes("\0")) {
    throw new Error("Bounded search query required");
  }
  // Node parseArgs honors --: leading hyphens remain query text, not flags.
  return [cli, action, "--json", "-n", "10", "--", query];
}
