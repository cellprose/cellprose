<script setup>
// The hero's numbers, from the 11 Nov 2026 run (site/data/run.json), each with its comparison and sample next to it,
// plus the 0.4 `ask` result from its own pre-registered run (E45).
import { withBase } from 'vitepress';
import { run, cellproseAcc, baselineAcc, ratios, wins, range } from '../lib/run.js';

const rw = run.corpora.realworld, sb = run.corpora.spreadsheetbench;
const turns = range(rw.arms.filter((a) => a.arm === 'agent_xlsx').map((a) => a.turns));
const mid = ratios([rw.verdicts, sb.verdicts], 'markitdown');
// "0.32–0.60×" as "40–68% less": the largest saving comes from the smallest ratio.
// E45 (experiments/E45-04-heldout.md): cost per correct answer of `ask` over `xlsx_pro` at list price, per model
// (Haiku 5.5, GPT-6 Luna, Sonnet 5.5, GPT-6.1 Sol). A separate run on a different set: never compared with run.json.
const ASK_RATIOS = [0.30, 0.29, 0.23, 0.42];
const pctLess = (xs) => `${Math.round(100 * (1 - Math.max(...xs)))}–${Math.round(100 * (1 - Math.min(...xs)))}`;
</script>

<template>
  <div class="stats">
    <div class="stat">
      <b data-f='=ACCURACY("Cellprose", "real-world")'>{{ cellproseAcc('realworld') }}%</b>
      <span>right on formula-heavy questions in one call, against {{ baselineAcc('realworld', 'csv') }}% for CSV and {{ baselineAcc('realworld', 'markitdown') }}% for MarkItDown ({{ rw.workbooks }} real-world workbooks, four models)</span>
    </div>
    <div class="stat">
      <b data-f='=1-CostPerCorrect("ask")/CostPerCorrect("XLSX agent")'>{{ pctLess(ASK_RATIOS) }}%</b>
      <span>less cost per correct answer with <a :href="withBase('/guide/ask')"><code>cellprose ask</code></a> (new in 0.4) than the strongest XLSX agent we built, and no more than 0.4 points less accurate on any model</span>
    </div>
    <div class="stat">
      <b data-f='=1-CostPerCorrect("Cellprose")/CostPerCorrect("MarkItDown")'>{{ pctLess(mid.map((v) => v.ratio)) }}%</b>
      <span>less cost per correct answer than MarkItDown, a win in {{ wins(mid) }} of {{ mid.length }} model-and-corpus pairs</span>
    </div>
  </div>
  <p class="small muted">
    Pre-registered run of {{ run.date }}: {{ rw.workbooks }} real-world and {{ sb.workbooks }} SpreadsheetBench held-out workbooks (reported separately; the accuracy figure above is the real-world set), {{ run.repeats }} repeats, every token priced as uncached.
    In that run, against CSV and against agents that open the <code>.xlsx</code> themselves, the cost of Cellprose text was mostly no different. The questions were written by us, and no one outside has reproduced the run.
    The <code>ask</code> figure is from a separate pre-registered run of 15 Dec 2026 on 16 private workbooks, four models, 2 repeats:
    we wrote the set, the XLSX agent is our own, and one accuracy gate was missed (GPT-6 Luna, 97.6% against 98%).
    <a :href="withBase('/benchmarks')">Full results and limitations</a>.
  </p>
</template>
