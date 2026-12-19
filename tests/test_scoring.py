from unittest.mock import Mock

from d4dj_utils.chart.chart import Chart, ChartInfo, NoteData, NoteType

from miyu_bot.bot.chart_scorer import ChartScorer


def regional_chart(level):
    # The regions use overlapping master IDs.
    master = Mock(id=123)
    master.assets.chart_master = {123: master}
    master.load_chart_data.return_value = Chart(
        "sample",
        [],
        [],
        [NoteData(3, NoteType.Tap1, 1.0)],
        ChartInfo(0, 2, [], 1.5, 2, level, [], []),
    )
    return master


def test_scoring_and_display_use_the_selected_region():
    jp = regional_chart(10)
    en = regional_chart(15)
    scorer = ChartScorer({123: jp})
    assert scorer.get_chart(123) is scorer.get_chart(jp)
    assert scorer.get_chart(en).info.level == 15
    assert scorer.score(jp, 1000, []) == 3149
    assert scorer.score(en, 1000, []) == 3300
    assert scorer.score(jp, 1000, []) == 3149
    jp.load_chart_data.assert_called_once()
    en.load_chart_data.assert_called_once()


def test_missing_chart_in_one_region_does_not_disable_the_other():
    jp = regional_chart(10)
    en = regional_chart(15)
    en.load_chart_data.side_effect = FileNotFoundError
    scorer = ChartScorer({123: jp})
    assert scorer.score(en, 1000, []) == 0
    assert scorer.score(jp, 1000, []) > 0
