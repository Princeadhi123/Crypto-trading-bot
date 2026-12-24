"""The drawdown limit: after a large enough fall from its highest value, the account buys nothing new until
the limit is reset by hand. Coins it holds are still sold by their rules and by the emergency stop."""
import logging

logger = logging.getLogger(__name__)


class RiskManager:
    def __init__(self, max_drawdown_percent: float = 50.0):
        self.max_drawdown_percent = max_drawdown_percent
        self.peak_portfolio_value = 0.0         # updated once per daily round
        self.circuit_breaker_active = False

    def update_peak_portfolio_value(self, portfolio_value: float) -> None:
        self.peak_portfolio_value = max(self.peak_portfolio_value, portfolio_value)

    def compute_current_drawdown_percent(self, portfolio_value: float) -> float:
        if self.peak_portfolio_value <= 0:
            return 0.0
        return max(0.0, (1 - portfolio_value / self.peak_portfolio_value) * 100)

    def is_drawdown_circuit_breaker_triggered(self, portfolio_value: float) -> bool:
        """Once triggered, it stays active until reset() is called."""
        drawdown = self.compute_current_drawdown_percent(portfolio_value)
        if not self.circuit_breaker_active and drawdown >= self.max_drawdown_percent:
            self.circuit_breaker_active = True
            logger.warning("Drawdown limit reached: %.2f%% down (limit %.2f%%). Buying is off until it is reset",
                           drawdown, self.max_drawdown_percent)
        return self.circuit_breaker_active

    def reset(self, portfolio_value: float) -> None:
        """Measure from the current value from now on, and allow buying again."""
        logger.info("Drawdown limit reset: highest value %.2f -> %.2f", self.peak_portfolio_value, portfolio_value)
        self.peak_portfolio_value = portfolio_value
        self.circuit_breaker_active = False
