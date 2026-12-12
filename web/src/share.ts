import { parseScenarios } from "./scenarios";
import type { Scenario } from "./types";

// A share link carries the scenarios in the URL fragment (after #), so it
// never reaches a server: deflate-compressed JSON in base64url.

const PREFIX = "#s=";

function toB64url(bytes: Uint8Array): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromB64url(text: string): Uint8Array<ArrayBuffer> {
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function pipe(bytes: Uint8Array<ArrayBuffer>, stream: CompressionStream | DecompressionStream): Promise<Uint8Array> {
  const out = new Response(new Blob([bytes]).stream().pipeThrough(stream));
  return new Uint8Array(await out.arrayBuffer());
}

/** The fragment for these scenarios, like "#s=…". */
export async function shareHash(scenarios: Scenario[]): Promise<string> {
  const json = JSON.stringify({ scenarios: scenarios.map(({ name, line }) => ({ name, line })) });
  const packed = await pipe(new TextEncoder().encode(json), new CompressionStream("deflate-raw"));
  return PREFIX + toB64url(packed);
}

/** Scenarios from a share fragment, null when there is none. Throws on a broken link. */
export async function readShareHash(hash: string): Promise<ReturnType<typeof parseScenarios> | null> {
  if (!hash.startsWith(PREFIX)) return null;
  let text: string;
  try {
    const bytes = await pipe(fromB64url(hash.slice(PREFIX.length)), new DecompressionStream("deflate-raw"));
    text = new TextDecoder().decode(bytes);
  } catch {
    throw new Error("The link is incomplete or damaged. Ask for it again, or check it was copied whole.");
  }
  return parseScenarios(text);
}
