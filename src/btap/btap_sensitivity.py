import copy
import logging
from src.btap.btap_parametric import BTAPParametric


# Class to manage Sensitivity analysis
class BTAPSensitivity(BTAPParametric):
    def compute_scenarios(self):
        # Create default options scenario. Uses first value of all arrays.
        default_options = copy.deepcopy(self.options)
        for key, value in self.options.items():
            default_options[key] = value[0]
        # Create scenario
        for key, value in self.options.items():
            # If more than one option. Iterate, create run_option for each one.
            if isinstance(value, list) and len(value) > 1:
                for item in value:
                    run_option = copy.deepcopy(default_options)
                    run_option[':algorithm_type'] = self.algorithm_type
                    run_option[key] = item
                    run_option[':scenario'] = key
                    # append scenario to list.
                    self.scenarios.append(run_option)
        message = f'Number of Scenarios {len(self.scenarios)}'
        logging.info(message)
        return self.scenarios

    @staticmethod
    def rank_sensitivity_ecms(df):

        # Create copy of dataframe.
        ranked_df = df.copy()

        # Get the value used for each sensitivity scenario and store it in a new column.
        ranked_df["scenario_value"] = ranked_df.values[
            ranked_df.index.get_indexer(ranked_df[':scenario'].index), ranked_df.columns.get_indexer(
                ranked_df[':scenario'])]

        # Rank ecms.
        ranked_df['energy_savings_rank'] = ranked_df['energy_eui_total_gj_per_m_sq'].rank(ascending=True)
        ranked_df['ghg_savings_rank'] = ranked_df['cost_utility_ghg_total_kg_per_m_sq'].rank(ascending=True)
        ranked_df['peak_shaving_rank'] = ranked_df['energy_peak_electric_w_per_m_sq'].rank(ascending=True)

        return ranked_df
