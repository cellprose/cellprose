---
cellprose: 0.3
note: '? = formula with no cached value; open and save in Excel or LibreOffice to compute'
---

Note: the first field of each table row is its row number, not a cell; column A is the second field.

# Sheet: Grid

## A1:D4

#|A|B|C|D
-|-|-|-|-
1|1||?|2
2|2|2||'?
3|3|?|?|?
4|4|||8

```arrays
B1:B3 = IF(A1:A3>1,A1:A3,"")
C1:C3 = A1:A3&""
D1:D9 = A1:A9*2
```

# Sheet: Loose

```cells
B1: ""
F1: ?
J1: 1
P1: 2
P5: 0.123457
```

```arrays
B1:B3 = A1:A3&""
F1:F3 = A1:A3*2
J1:J3 = A1:A3+1
P1:P5 = A1:A5/3
```
