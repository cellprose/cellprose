---
cellprose: 0.3
---

Note: the first field of each table row is its row number, not a cell; column A is the second field.

# Sheet: Ties

## A1:B7

#|A|B
-|-|-
1|Kind|Result
2|Tie, even digit before it|123456
3|Tie, odd digit before it|123458
4|Negative tie, even|-123456
5|Negative tie, odd|-123458
6|Tie in the fraction|12345.8
7|Not a tie|123457

```formulas
B2 = 123456.5
B3 = 123457.5
B4 = -123456.5
B5 = -123457.5
B6 = 12345.75
B7 = 123456.6
```
