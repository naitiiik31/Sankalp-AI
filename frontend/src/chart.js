export function completionFillPercentage(completed, scheduled) {
  const completionRatio = scheduled > 0 ? Math.min(completed / scheduled, 1) : 0
  return completionRatio * 100
}
