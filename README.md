# FPLTransfers

A Python package which uses the public Fantasy Premier League API to analyse a team and work out optimum transfers.

Has functions to do wildcard, single and double gameweek transfers.

Still a work in progress.

## Download FPLTransfers

FPLTransfers is available on PYPI under the package name `FPLTransfers`. It can be downloaded using pip:

`pip install FPLTransfers`

## Use Guide

FPLTransfers can be used with an existing FPL team or just accessing the FPL API directly. The wildcard function works without a team, the single and double transfers need your team ID. No login is needed.

Your team ID is the number in the URL of the "Points" page on the FPL website, for example `https://fantasy.premierleague.com/entry/1234567/event/14` has team ID `1234567`.

Initialise the connection to the FPL API like so:

`conn = FPLTransfers.FPLTransfers()`

or, supplying a team ID:

`conn = FPLTransfers.FPLTransfers(team_id=1234567)`

Transfers are suggested from the team and bank as they were at the most recent gameweek deadline, so transfers you have made since then are not taken into account.

Each of the transfer functions can specify the number of weeks to look ahead to calculate the transfer. It is automatically set to be 5 weeks. Examples of all the transfer functions are shown below:

```
conn.wildcard(no_weeks=5)
conn.single_transfer(no_weeks=5)
conn.double_transfer(no_weeks=5)
```

This documentation is incomplete and needs further expanding on.
