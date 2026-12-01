import pytest
from evaluation.metrics import metrics


def test_perfect_separation():
    assert metrics([.9,.8,.2,.1],[1,1,0,0],.5) == {'FAR':0.,'FRR':0.,'approx_EER':0.,'ROC_AUC':1.}


def test_ties_and_invalid_pairs():
    assert metrics([.5,.5],[1,0],.5)['ROC_AUC'] == .5
    with pytest.raises(ValueError): metrics([.9],[1],.5)
