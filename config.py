"""CloudWise system parameters and fictional ABES Cloud rates (Problem 2 PDF, page 1)."""
TARGET_UTILISATION = 0.70
MIN_INSTANCES = 1
SCALE_UP_DELAY_HOURS = 1
HOURS_PER_MONTH = 720
DAYS_PER_MONTH = 30

# ABES Cloud fictional rate card. Keep values centralized as required.
RATE_CARD = {
    "iaas": {
        "small": {"price_per_hour": 4, "capacity_rps": 100, "vcpu": 2, "ram_gb": 4},
        "medium": {"price_per_hour": 8, "capacity_rps": 200, "vcpu": 4, "ram_gb": 8},
        "large": {"price_per_hour": 16, "capacity_rps": 400, "vcpu": 8, "ram_gb": 16},
    },
    "reserved_discount": 0.40,
    "paas": {"price_per_instance_hour": 6, "capacity_rps": 150},
    "saas": {"price_per_user_month": 150},
    "on_premise": {"server_one_time": 240000, "power_upkeep_month": 3000, "server_capacity_rps": 400, "amortisation_months": 36},
    "storage_per_gb_month": 2,
    "data_out_per_gb": 5,
}
