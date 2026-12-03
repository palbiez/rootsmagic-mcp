# RootsMagic date fields

`EventTable.Date` is not stored as an ISO date. Observed exact values use a pattern such as:

`D.+20150627..+00000000..`

`EventTable.SortDate` contains a large 64-bit ordering value. `9223372036854775807` is also used as a blank sentinel.
Range dates are not assumed by this project. Approximate values remain a year plus descriptive text and are not silently
converted into exact dates. Unknown variants are preserved.

## Implementation rules

- Preserve the raw date and sort value together.
- Do not parse the value with `datetime.fromisoformat`.
- Return unknown prefixes and precision markers losslessly.
- Use sort values for ordering only, not as calendar dates.
- Add tests for exact, approximate, range, and open dates before normalizing them.

`inspect_rootsmagic_date` conservatively recognizes only the verified exact pattern and marks the known blank sentinel.
For example, `KH8P-FKD` has the raw birth value `D.+17650113..+00000000..`, corresponding to 13 January 1765.
