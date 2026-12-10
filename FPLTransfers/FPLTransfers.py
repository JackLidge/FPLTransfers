import pandas
import requests

BASE_URL = 'https://fantasy.premierleague.com/api'

# Player attributes taken from the bootstrap-static "elements" list, and the
# shorter names they are renamed to in self.data.
PLAYER_ATTRIBUTES = ['first_name', 'second_name', 'element_type', 'team', 'total_points', 'form',
                     'points_per_game', 'dreamteam_count', 'now_cost', 'chance_of_playing_next_round',
                     'bps', 'selected_by_percent']
PLAYER_COLUMNS = ['first_name', 'second_name', 'pos', 'team', 'points', 'form', 'ppg', 'dreamteam',
                  'cost', 'chance', 'bps', '%']
NORMALISED_COLUMNS = ['points', 'dreamteam', 'bps', 'form', 'ppg', 'av_difficulty']
POSITION_NAMES = {'1': 'Goalkeeper', '2': 'Defender', '3': 'Midfielder', '4': 'Forward'}
# Columns printed for each transfer option.
STAT_COLUMNS = ['team', 'cost', 'overall', 'points', 'form', 'ppg', 'dreamteam', 'bps', 'av_difficulty',
                'chance', '%']


class FPLTransfers():
    '''
    Calculates optimum transfers using the public Fantasy Premier League API.
    '''

    def __init__(self, team_id=None):
        '''
        Parameters
        ----------
        team_id: int, optional
            The FPL team ID to suggest transfers for. It is the number in the URL of the
            "Points" page on the FPL website. Required for single_transfer and double_transfer,
            not needed for wildcard.
        '''
        self._team_id = team_id
        self._session = requests.Session()

    def _get(self, path):
        '''
        Fetches an FPL API endpoint and returns the decoded JSON.
        '''
        response = self._session.get(f'{BASE_URL}/{path}', timeout=30)
        response.raise_for_status()
        return response.json()

    def _ensure_costs_work(self, money_left, it):
        '''
        Returns
        -------
        result:  boolean
            Returns True if the difference between actual money spent and total average money spent is
            less than the tolerance defined by the exponential decay equation which reaches approximately
            0 at x=15.
        '''
        def func(x):
            return -1.35 * (0.8 ** ((1/15) + x)) + 1.05
        tol = func(it)

        if it == 13:
            mean_money_left = 10
        elif it == 14:
            mean_money_left = 4.5
        elif it == 15:
            mean_money_left = 0.1
        else:
            mean_money_left = 100 - ((100 / 15) * it)
        result = 0 < mean_money_left / money_left < (1 - tol) + 1
        return result

    def normalise(self, df=None):
        '''
        Adds a weighted "overall" score, built from each scoring attribute scaled by its maximum.
        The attribute columns themselves keep their real values.
        '''
        scaled = df[NORMALISED_COLUMNS] / df[NORMALISED_COLUMNS].max()
        df['overall'] = (scaled['points'] * 0.2) + (scaled['form'] * 0.3) + (scaled['ppg'] * 0.15) + \
            (scaled['dreamteam'] * 0.1) + (scaled['bps'] * 0.1) + (scaled['av_difficulty'] * 0.15)
        return df

    def _average_difficulty(self, bootstrap, no_weeks):
        '''
        Returns a Series mapping team ID to 5 minus its mean fixture difficulty over the next
        no_weeks gameweeks, so that easier fixtures give a higher value.
        '''
        next_event = next((event['id'] for event in bootstrap['events'] if event['is_next']), None)
        if next_event is None:
            # The season has finished, so there are no upcoming fixtures.
            return pandas.Series(dtype=float)

        rows = []
        for fixture in self._get('fixtures/?future=1'):
            if fixture['event'] is None:
                # Postponed fixtures have no gameweek yet.
                continue
            rows.append((fixture['team_h'], fixture['event'], fixture['team_h_difficulty']))
            rows.append((fixture['team_a'], fixture['event'], fixture['team_a_difficulty']))
        fixtures = pandas.DataFrame(rows, columns=['team', 'event', 'difficulty'])

        in_window = (fixtures['event'] >= next_event) & (fixtures['event'] < next_event + no_weeks)
        return 5 - fixtures[in_window].groupby('team')['difficulty'].mean()

    def _get_players(self, no_weeks):
        '''
        Builds self.data: one row per player, indexed by player ID.
        '''
        bootstrap = self._get('bootstrap-static/')
        data = pandas.DataFrame.from_records(bootstrap['elements'], index='id')
        data = data[PLAYER_ATTRIBUTES]
        self.original_attributes = PLAYER_ATTRIBUTES
        data.columns = PLAYER_COLUMNS

        # Teams with no fixtures in the window (blank gameweeks) score 0.
        av_difficulty = self._average_difficulty(bootstrap, no_weeks)
        data['av_difficulty'] = data['team'].map(av_difficulty).fillna(0).astype(float)

        team_names = {team['id']: team['name'] for team in bootstrap['teams']}
        data['team'] = data['team'].map(team_names)

        data['pos'] = data['pos'].astype(str)
        data[['points', 'dreamteam']] = data[['points', 'dreamteam']].astype(int)
        data[['form', 'ppg', 'cost', 'bps', '%']] = data[['form', 'ppg', 'cost', 'bps', '%']].astype(float)
        data['chance'] = data['chance'].fillna(100)
        data['cost'] = data['cost'] / 10
        self.data = data

    def _get_user_team(self):
        '''
        Returns the team's picks from the most recent gameweek deadline, indexed by player ID,
        and sets self._bank to the money in the bank at that deadline.
        '''
        if self._team_id is None:
            raise ValueError('team_id is not provided, the functionality which has been called requires a team_id')

        entry = self._get(f'entry/{self._team_id}/')
        event = entry['current_event']
        if event is None:
            raise ValueError(f'Team {self._team_id} has not played a gameweek yet')

        picks = self._get(f'entry/{self._team_id}/event/{event}/picks/')
        self._bank = picks['entry_history']['bank'] / 10
        return pandas.DataFrame.from_records(picks['picks'], index='element')

    def _replacement_options(self, player, cur_team, all_players):
        '''
        Returns the players who could replace player, best "overall" first: same position, not already
        in the team, affordable with the money in the bank, a higher "overall" score and more than 51%
        chance of playing next round.
        '''
        options = all_players[(all_players['pos'] == player.pos)
                              & ~all_players.index.isin(cur_team.index)
                              & (all_players['cost'] < player.cost + self._bank)
                              & (all_players['overall'] > player.overall)
                              & (all_players['chance'] > 51)]
        return options.sort_values('overall', ascending=False)

    def _print_options(self, player, options):
        '''
        Prints the outgoing player's stats followed by the stats of each replacement option.
        '''
        print(f"\n{POSITION_NAMES[player.pos]}: replacing {player.first_name} {player.second_name} "
              f"(£{self._bank:.1f}m in the bank)")
        if options.empty:
            print('  No better affordable replacements')
            return
        table = pandas.concat([player.to_frame().T, options]).infer_objects()
        table.insert(0, 'name', table['first_name'] + ' ' + table['second_name'])
        table.insert(0, 'rank', ['out'] + [str(i) for i in range(1, len(options) + 1)])
        print(table[['rank', 'name'] + STAT_COLUMNS].round(2).to_string(index=False))

    def _transfer_finder(self, cur_team, all_players, n_options=5):
        '''
        For each position, finds the lowest ranked player in cur_team, prints the top n_options
        replacements for them, and returns the best replacement for each position.
        '''
        full_set = []
        for pos in POSITION_NAMES:
            player = cur_team.loc[cur_team['pos'] == pos].sort_values('overall').iloc[0]
            options = self._replacement_options(player, cur_team, all_players)
            self._print_options(player, options.head(n_options))
            if not options.empty:
                best = options.iloc[0]
                full_set.append({'existing player': player.first_name + ' ' + player.second_name,
                                 'new player': best.first_name + ' ' + best.second_name,
                                 'diff': best.overall - player.overall,
                                 'ex_pl_id': player.name,
                                 'n_pl_id': best.name})
        return full_set

    def single_transfer(self, no_weeks=5):
        '''
        Finds the best transfer to do based on the following methodology:
            - Finds the lowest ranked player by position (based on "overall" metric)
            - Finds the player with the highest "overall" rank in that position that is within cost
            - Finds the difference in "overall" rank between existing player and new player
            - Recommends the transfer with the highest difference
        '''
        user_team = self._get_user_team()
        self._get_players(no_weeks=no_weeks)
        data = self.normalise(df=self.data)

        cur_team = data.loc[user_team.index].sort_values('overall', ascending=False)
        data = data.sort_values('overall', ascending=False)
        self.current_team = cur_team
        full_set = self._transfer_finder(cur_team, data)

        try:
            diff_val = max([i['diff'] for i in full_set])
            idx = [i['diff'] for i in full_set].index(diff_val)
            print(f"\nReplace {full_set[idx]['existing player']} with {full_set[idx]['new player']}")
        except ValueError:
            print('\nNo transfers to do this week')

    def double_transfer(self, no_weeks=5):
        '''
        - Check first to see if any players are "chance" < 51 and find highest differential for those players.
        - Otherwise do same as single transfer for first player.
        - Remove first player transfer from current team and replacement from data
        - Perform the same operation again
        '''
        user_team = self._get_user_team()
        self._get_players(no_weeks=no_weeks)
        data = self.normalise(df=self.data)

        cur_team = data.loc[user_team.index].sort_values('overall', ascending=False)
        data = data.sort_values('overall', ascending=False)
        self.current_team = cur_team

        # Run the _transfer_finder code twice, removing found player each time.
        for transfer_no in range(1, 3):
            print(f'\n===== Transfer {transfer_no} of 2 =====')
            full_set = self._transfer_finder(cur_team, data)
            try:
                diff_val = max([i['diff'] for i in full_set])
                idx = [i['diff'] for i in full_set].index(diff_val)
                print(f"\nReplace {full_set[idx]['existing player']} with {full_set[idx]['new player']}")
                data = data.drop(index=full_set[idx]['n_pl_id'])
                cur_team = cur_team.drop(index=full_set[idx]['ex_pl_id'])
            except ValueError:
                print('No transfers to do this week')

    def wildcard(self, no_weeks=5):
        '''
        Finds the best team to create using a wildcard based on the following methodology:
            - Filters player list by those with >51% chance of playing next round and sorts by "overall" column
            - Iterates through the list fifteen times to fill squad
            - Checks the player is in a position which still needs to be filled and hasn't already been picked
            - Checks whether the selected player is within a tolerance price
                - If the player is within the tolerance price, moves on to find the next place in the squad
                - If not, moves to the next player in the list to see if they fulfill all the criteria
        '''
        self._get_players(no_weeks)
        data = self.data
        data = self.normalise(df=data)
        element_type = {'1': 2, '2': 5, '3': 5, '4': 3}
        player_list = []

        # This implementation is also messy - I have filtered both lists for players likely to play
        # and sorted but "overall" rank. Need to figure out a way to do this without creating a separate list
        eval_data = data.loc[data['chance'] > 51]
        eval_data = eval_data.sort_values(by='overall', ascending=False).reset_index(drop=True)
        data = data.loc[data['chance'] > 51]
        data = data.sort_values(by='overall', ascending=False).reset_index(drop=True)

        for i in range(16):
            for j, val in enumerate(data.iterrows()):
                if element_type[val[1]['pos']] >= 1 and not val[0] in player_list:
                    player_list.append(val[0])
                    players_temp = data.iloc[player_list]
                    try:
                        money_left = 100 - sum(players_temp['cost'])
                    except (AttributeError, NameError) as e:
                        money_left = 100
                    result = self._ensure_costs_work(money_left, i)
                    if result == True:
                        element_type[val[1]['pos']] -= 1
                        eval_data = eval_data.drop(val[0])
                        break
                    else:
                        player_list = player_list[:-1]
        return data.iloc[player_list]
