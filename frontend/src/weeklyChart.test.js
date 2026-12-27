import assert from 'node:assert/strict'
import test from 'node:test'
import { completionFillPercentage } from './chart.js'

test('completionFillPercentage matches exact daily completion ratios', () => {
  assert.equal(completionFillPercentage(0, 0), 0)
  assert.equal(completionFillPercentage(0, 2), 0)
  assert.equal(completionFillPercentage(1, 1), 100)
  assert.equal(completionFillPercentage(1, 2), 50)
  assert.equal(completionFillPercentage(2, 2), 100)
  assert.ok(Math.abs(completionFillPercentage(1, 3) - (100 / 3)) < 1e-9)
  assert.equal(completionFillPercentage(3, 2), 100)
})
