import argparse
import logging

from linkedin.csv_launcher import launch_connect_follow_up_campaign
from linkedin.network_connect_launcher import launch_network_connect_campaign
from linkedin.post_csv_launcher import launch_like_reshare_campaign

logging.getLogger().handlers.clear()
logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OpenOutreach launcher")
    parser.add_argument("handle", nargs="?", default=None, help="LinkedIn account handle")
    parser.add_argument(
        "--campaign",
        choices=["connect_follow_up", "like_reshare", "network_connect"],
        default="connect_follow_up",
        help="Campaign to run",
    )
    args = parser.parse_args()

    if args.campaign == "like_reshare":
        launch_like_reshare_campaign(args.handle)
    elif args.campaign == "network_connect":
        launch_network_connect_campaign(args.handle)
    else:
        launch_connect_follow_up_campaign(args.handle)
