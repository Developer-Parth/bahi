function toBase64(bytes) {
    return btoa(String.fromCharCode(...new Uint8Array(bytes)));
}
export async function createDeviceKeys() {
    const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
    const spki = await crypto.subtle.exportKey("spki", pair.publicKey);
    const body = toBase64(spki)
        .match(/.{1,64}/g)
        .join("\n");
    const publicPem = `-----BEGIN PUBLIC KEY-----\n${body}\n-----END PUBLIC KEY-----\n`;
    return { privateKey: pair.privateKey, publicPem };
}
export async function signPayload(privateKey, bytes) {
    const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, privateKey, bytes);
    const raw = new Uint8Array(signature);
    let binary = "";
    for (const byte of raw)
        binary += String.fromCharCode(byte);
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
export async function importPrivateKey(jwk) {
    return crypto.subtle.importKey("jwk", jwk, { name: "ECDSA", namedCurve: "P-256" }, true, ["sign"]);
}
