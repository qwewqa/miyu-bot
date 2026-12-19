import functools
from typing import Dict, Tuple, Union, List, Optional

from d4dj_utils.chart.chart import Chart
from d4dj_utils.chart.score_calculator import ChartScoringData, get_chart_scoring_data
from d4dj_utils.master.asset_manager import AssetManager
from d4dj_utils.master.chart_master import ChartMaster
from d4dj_utils.master.skill_master import SkillMaster


class ChartScorer:
    def __init__(self, chart_masters: Dict[int, ChartMaster]):
        self.chart_masters = chart_masters
        # Cache by data source as well as ID. The two regions can have
        # different notes or timings even when the master fields compare equal.
        self._chart = functools.lru_cache(maxsize=128)(self._load_chart)
        self._summary = functools.lru_cache(maxsize=8192)(self._build_summary)

    def score(
        self,
        chart: Union[ChartMaster, Chart],
        power: int,
        skills: List[SkillMaster],
        fever_score_up: float = 0.0,
        enable_fever: bool = True,
        passive_score_up: float = 0.0,
        auto_score_up: float = 0.0,
        manual_score_up: float = 0.0,
        disable_soflan: bool = False,
        autoplay: bool = False,
        accuracy: float = 1.0,
        enable_combo_bonus: bool = True,
        combo_score_up: float = 0.0,
        long_combo_score_up: float = 0.0,
    ) -> float:
        if isinstance(chart, Chart):
            scoring_data = get_chart_scoring_data(
                chart, [s.max_seconds for s in skills]
            )
        else:
            scoring_data = self.get_scoring_data(
                chart, tuple(s.max_seconds for s in skills)
            )
            if scoring_data is None:
                return 0
        return scoring_data.score(
            power=power,
            skills=skills,
            fever_score_up=fever_score_up,
            passive_score_up=passive_score_up,
            auto_score_up=auto_score_up,
            manual_score_up=manual_score_up,
            enable_fever=enable_fever,
            disable_soflan=disable_soflan,
            autoplay=autoplay,
            accuracy=accuracy,
            combo_bonus_multiplier=enable_combo_bonus,
            combo_score_up=combo_score_up,
            long_combo_score_up=long_combo_score_up,
        )

    @staticmethod
    def _load_chart(assets: AssetManager, cid: int) -> Optional[Chart]:
        try:
            return assets.chart_master[cid].load_chart_data()
        except FileNotFoundError:
            return None

    def _build_summary(
        self, assets: AssetManager, cid: int, skill_durations: Tuple[float, ...]
    ) -> Optional[ChartScoringData]:
        chart = self._chart(assets, cid)
        return get_chart_scoring_data(chart, skill_durations) if chart else None

    def get_chart(self, chart: ChartMaster | int, /) -> Optional[Chart]:
        # Legacy ID-only lookups retain the previous JP-first default.
        master = self.chart_masters[chart] if isinstance(chart, int) else chart
        return self._chart(master.assets, master.id)

    def get_scoring_data(
        self, cid: ChartMaster | int, skill_durations: Tuple[float, ...]
    ) -> Optional[ChartScoringData]:
        master = self.chart_masters[cid] if isinstance(cid, int) else cid
        return self._summary(master.assets, master.id, skill_durations)
