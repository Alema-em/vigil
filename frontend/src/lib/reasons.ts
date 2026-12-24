const MODEL_REASONS = new Set([
  "amount is unusually high for this account",
  "payment arrived unusually soon after the previous one",
  "payment far from the account's home area",
  "merchant category is unusual for this account",
  "payment from a device not seen on this account",
  "many payments on this card in the last 10 minutes",
  "the payment looks unusual compared with recent normal traffic",
]);

export function isModelReason(reason: string): boolean {
  return MODEL_REASONS.has(reason);
}
