import allure
import llmbroker

from dinary.analytics_chat import CHAT_ALIAS, key_ref, provider_label


@allure.epic("Analytics")
@allure.feature("Chat key")
def test_the_chat_model_is_described_by_the_paid_catalog():
    row = next(row for row in llmbroker.curated_paid() if row.alias == CHAT_ALIAS)
    assert (key_ref(), provider_label()) == (row.provider.api_key_ref, row.provider.label)
    assert key_ref()
    assert provider_label()
