"""Symbols, data sources and history lengths. Rule thresholds are added in step 2."""

TIMEFRAMES = ["1h", "4h", "1d", "1w"]

# Pandas offsets for each timeframe (used to decide whether a bar has closed).
TF_DELTA = {"1h": "1h", "4h": "4h", "1d": "1D", "1w": "7D"}

SYMBOLS = {
    "BTC": {"name": "비트코인", "binance": "BTCUSDT", "yahoo": "BTC-USD"},
    "ETH": {"name": "이더리움", "binance": "ETHUSDT", "yahoo": "ETH-USD"},
    "GOLD": {"name": "금", "yahoo": "GC=F"},
    "SILVER": {"name": "은", "yahoo": "SI=F"},
    "KRW": {"name": "원/달러", "yahoo": "KRW=X"},
    "JPY": {"name": "엔/달러", "yahoo": "JPY=X"},
}

# How many closed bars to keep per timeframe (None = all available history).
# 365-MA needs >= 365 bars; the extra history feeds the past statistics (rules §4).
HISTORY = {"1h": 3000, "4h": 8000, "1d": None, "1w": None}  # 4h: ~3.6y = 3y backtest + MA365 warm-up

# Yahoo serves at most ~730 days of 1h data.
YAHOO_1H_DAYS = 729

BINANCE_HOSTS = ["https://data-api.binance.vision", "https://api.binance.com"]
YAHOO_HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
BGEOMETRICS = "https://bitcoin-data.com/v1"

HTTP_TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (MA-Desk personal dashboard)"

CACHE_DIR = "data/cache"
ONCHAIN_MAX_AGE_HOURS = 20

# ---------------------------------------------------------------------------
# Rule engine thresholds (RULES.md §4). Starting points: tune after seeing real data.
# ---------------------------------------------------------------------------
MAS = [7, 21, 60, 120, 224, 365]
RSI_LEN = 14
ATR_LEN = 14

CONFIRM_MIN_BARS = 6        # 7>21>60 (or reverse) held at least this many bars
CONFIRM_MIN_GAP_ATR = 0.6   # |MA7 - MA60| >= 0.6 ATR
SLOPE_LOOKBACK = 5          # MA60 slope = MA60[t] - MA60[t-5]
FLIP_WINDOW = 30            # count alignment entries in the last 30 bars ...
FLIP_MAX = 3                # ... must be <= 3
RELEASE_BROKEN_BARS = 3     # confirmed state ends after 3 consecutive bars without the alignment

SCORE_WEIGHTS = {"align": 30, "hold": 20, "gap": 15, "slope": 15, "calm": 10, "long": 10}
SLOPE_FULL_ATR = 0.25       # MA60 move over SLOPE_LOOKBACK bars that earns the full slope score

SETUP_SPREAD_PCT = 12.0     # |MA60 - MA365| / MA365 >= 12% ...
SETUP_SPREAD_LOOKBACK = 60  # ... at some bar in the 60 bars before the sideways run began
SETUP_MIN_SIDEWAYS = 60     # sideways (= not confirmed) run of at least 60 bars
SETUP_MAX_BARS_AFTER = 18   # setup lasts 18 bars after the bullish confirmation

DIV_PIVOT = 5               # pivot = extreme of 5 bars on each side; confirmed 5 bars later
DIV_MIN_GAP, DIV_MAX_GAP = 8, 80
DIV_BULL_RSI_MAX = 25       # bullish divergence only from oversold: first low's RSI <= 25
DIV_BEAR_RSI_MIN = 75       # bearish divergence only from overbought: first high's RSI >= 75
DIV_DONE_RSI = 50           # after confirmation, RSI back to 50 = the divergence has done its job
# ... or it expires after this many bars (80th percentile of bars to RSI 50 in 6 symbols' history, 2026-12)
DIV_MAX_AGE = {"1h": 24, "4h": 30, "1d": 21, "1w": 28}

NEAR_DAILY_MAS = [21, 120, 224, 365]
NEAR_DAILY_PCT = 2.0
NEAR_WEEKLY_MAS = [120]
NEAR_WEEKLY_PCT = 3.0

ZONE_RANGE_PCT = 20.0       # look for evidence within 20% of the current price
ZONE_WIDTH_PCT = 0.8        # cluster width = max(0.8% of price, 0.7 x 4H ATR)
ZONE_WIDTH_ATR = 0.7
ZONE_POINTS = {"htf_ma": 2.0, "divergence": 2.0, "swing": 1.5, "holder": 1.5, "ma_4h": 1.0}
ZONE_SWING_LOOKBACK = 120   # 4H pivot highs/lows from the last 120 bars
ZONE_DIV_TFS = ("4h", "1d")   # active divergences on these timeframes count as zone levels
ZONE_TARGET_MIN_SCORE = 2.0
STOP_ATR = 1.0
RR_GOOD, RR_OK = 2.0, 1.0

RSI_OVERBOUGHT, RSI_OVERSOLD = 70, 30
MVRV_CHEAP, MVRV_HOT = 0.0, 3.0

STATS_FORWARD_BARS = 24
STATS_MIN_EPISODES = 10     # fewer independent episodes than this -> "표본 적음"

HISTORY_BARS = 120          # state strip per timeframe on the page
CHART_BARS = 500            # 4H candles sent to the page chart (first view shows the last 300)
LINE_BARS = 2000            # 4H closes for the plan chart, so zooming out shows older prices

SITE_DATA_DIR = "site/data"

# ---------------------------------------------------------------------------
# Grades shown next to results: 유력 > 충분 > 적절 (each with a short reason)
# ---------------------------------------------------------------------------
GRADES = ["유력", "충분", "적절"]
GRADE_DIV_RSI_DIFF = 5.0                          # RSI difference between the two pivots
GRADE_DIV_HTF = ["1d", "1w"]                      # daily or weekly divergence counts as one point
GRADE_ZONE = {"유력": 6.0, "충분": 3.5}            # zone score thresholds

# ---------------------------------------------------------------------------
# Long-term (BTC): accumulation zone = LTH realized price -LT_ZONE_TOP_PCT% down to -LT_ZONE_BOTTOM_PCT%
# (the band commonly watched by on-chain analysts)
# ---------------------------------------------------------------------------
LT_ZONE_TOP_PCT = 5.0
LT_ZONE_BOTTOM_PCT = 20.0
BACKTEST_YEARS = 3

# 판단 근거 2 · 추세 구간 (engine/matrend.py):
#   sideways = MA 7·21·60 all stayed inside a band of MAT_SQUEEZE x ATR over the last MAT_WINDOW bars;
#   up/down = 7>21>60 (7<21<60) with MA7-MA60 at least MAT_GAP x ATR; a change needs MAT_HOLD bars.
# The band is in ATR, i.e. a percentage scaled to each symbol's normal move (BTC 4H about 2.2%,
# gold about 1.6%): a fixed % made KRW/JPY 1H 100% sideways and daily/weekly never sideways.
# Chosen with research/ma_trend_research.py (385 settings: ATR, fixed %, own-history quantile).
# 2026-12-06: direction from Supertrend(10, 2) instead of MA order (MAT_METHOD "st"); MAT_GAP is
# used only by the older "ma" method. research/trend_filter_research.py: labels against the last
# 12 bars' move 13% -> 2.5%, big moves missed 29% -> 8%, sideways share unchanged (~22%).
MAT_METHOD = "st"
MAT_ST_LEN = 10
MAT_ST_MULT = 2.0
MAT_MAS = (7, 21, 60)
MAT_GAP = 1.25
MAT_SQUEEZE = 2.0
MAT_HOLD = 3
MAT_MODE = "atr"
MAT_WINDOW = 12

# ---------------------------------------------------------------------------
# Indicator board (site/index.html, engine/board.py). New indicators only: nothing above uses these.
# ---------------------------------------------------------------------------
BIS_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.US+JP+KR"
BIS_START = "2000-01-01"
RATES_MAX_AGE_HOURS = 20            # policy rates: at most one download a day
# Policy rates, first choice per country (BIS is the fallback, data/rates_manual.csv beats BIS)
FRED_API_URL = "https://api.stlouisfed.org/fred/series/observations"   # needs FRED_API_KEY
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"       # same series, no key
FRED_SERIES = {"US_U": "DFEDTARU", "US_L": "DFEDTARL"}                 # Fed target range, upper / lower
FRED_START = "2008-12-16"           # the target range starts here (before: one target rate, from BIS)
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch"                # needs ECOS_API_KEY
ECOS_STAT, ECOS_ITEM = "722Y001", "0101000"                            # 한국은행 기준금리, daily
ECOS_START = "20000101"
RATES_API_MAX_AGE_HOURS = 3         # FRED / ECOS: every 3 hours (a new decision shows the next day)
RATES_MANUAL = "data/rates_manual.csv"
# From the Mar 2017 decision on, a new Fed range takes effect the day after the decision (FRED dates the
# change on the effective day); earlier changes took effect on the decision day
FED_EFFECTIVE_NEXT_DAY_FROM = "2017-03-01"

BOARD_MVRV_LINE = 1.0               # MVRV below 1 = the average holder is at a loss
BOARD_MVRV_MERGE_DAYS = 60          # below-1 runs this close together count as one episode
BOARD_RISK_START = "2013-01-01"     # risk index: percentile against the whole record since this day
BOARD_RISK_LINE = 10                # risk index below 10 = condition met
BOARD_RISK_LOW_DAYS = 400
BOARD_MAYER_DAYS = 200
BOARD_FLOOR = (0.75, 0.90)          # estimated floor = realized price x 0.75 ~ 0.90 (own estimate)
# Bear-market bottoms where the price / realized price multiple is shown (daily closing lows)
BOARD_BOTTOM_MULTIPLE_DATES = ["2011-10-19", "2015-01-14", "2018-12-15", "2022-11-09"]
BOARD_ROI_DAYS = 720
BOARD_FED_HIKE_QUIET_DAYS = 365     # first hike = a rise after at least this long without a rise
BOARD_ROI_EVENTS = {
    "halving": ["2012-11-28", "2016-07-09", "2020-05-11", "2024-04-20"],
    "peak": ["2013-12-04", "2017-12-16", "2021-11-08", "2025-10-06"],    # Coin Metrics daily closing highs
    "bottom": ["2015-01-14", "2018-12-15", "2022-11-21"],
}
# Days after which the page shows "N일 전 데이터" (holders are about a week behind by design)
BOARD_MAX_AGE_DAYS = {"coinmetrics": 3, "holders": 10, "rates": 14, "carry": 5}

# ---- board card "금리 차 · 엔/달러" (engine/carry.py)
CARRY_FRED = {"us2y": "DGS2", "nasdaq": "NASDAQCOM"}   # FRED daily; NASDAQCOM = Nasdaq, Inc. via FRED
CARRY_FRED_START = "1990-01-01"
MOF_JGB_ALL_URL = "https://www.mof.go.jp/jgbs/reference/interest_rate/data/jgbcm_all.csv"   # up to last month
MOF_JGB_CUR_URL = "https://www.mof.go.jp/jgbs/reference/interest_rate/jgbcm.csv"            # this month
CARRY_MAX_AGE_HOURS = 20            # all three: once a day
CARRY_START = "1996-10-30"          # "전체" = from the start of the yen daily data
CARRY_FILL_DAYS = 3                 # holidays differ between US / Japan: carry a value at most 3 days
CARRY_DROP = 0.25                   # 2-year spread at least 0.25%p below its 60-day high
CARRY_DROP_DAYS = 60
CARRY_EVENT_GAP_DAYS = 30           # drops less than 30 days apart are one episode
CARRY_AFTER_DAYS = (30, 90)         # yen change measured this many days after an episode starts
CARRY_CORR_DAYS = 90
CARRY_CHANGE_DAYS = 60              # card: change over the last 60 days
CARRY_CARD_DAYS = 730               # card mini chart: last 2 years
