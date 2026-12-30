# Validation

This method was written before testing started. Any change to it will be listed in the changelog with the reason.

## Question
How close is a planning total, made from drawings alone, to the construction bids an owner later received?

## Choosing projects
- Use projects with publicly posted drawings and publicly posted bid results.
- Keep to one building type and one type of work, such as interior renovations of schools.
- List every project considered, and give the reason for each one left out.
- Do not use confidential drawings, prices or estimates.

## Two separate groups
1. **Rate projects:** their public prices build the rate pack.
2. **Test projects:** they are used only for testing. Their prices never enter the rate pack before their own test is locked.

Which group a project goes in is decided before anyone opens its bid results.

## Steps for each test project
1. Download the drawings. Record the source, link and date.
2. Do the takeoff and set the status of each scope item. Record every assumption.
3. Run the estimate. Lock it by saving the inputs, outputs, tool version and date in a commit.
4. Only then open the bid results.
5. Compare with the **median of the responsive bids**. Also report the low bid and the number of bidders.
6. Explain the largest differences. Do not change the locked estimate.

## What is reported
- The difference for every test project, including misses
- The median absolute difference, and how many projects are within 10% and 20%
- The size of the line or trade differences where a breakdown is public, because errors can cancel out in a total

A rerun after a rule change is labeled "not blind" and is never counted as a test result.

## Known limits
- Public bid drawings are usually finished designs. Results on them may be better than results on early designs.
- A small number of projects cannot prove general accuracy.
- Bids depend on the market on bid day.

## Results
| Project | Type | Locked estimate | Median bid | Difference | Low bid | Bidders | Tool version |
|---|---|---|---|---|---|---|---|
