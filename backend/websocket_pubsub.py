
"""Redis Pub/Sub for cross-worker WebSocket notifications."""

import asyncio
import json
import logging

from backend.redis_client import redis_client

log = logging.getLogger("ledger.websocket.pubsub")

WEBSOCKET_NOTIFICATION_CHANNEL = "ledger:websocket:notifications"


def publish_notification(email: str, message: str) -> int:
    """Publish a notification to all application workers."""
    payload = json.dumps({
        "email": email,
        "message": message,
    })

    return int(
        redis_client.publish(
            WEBSOCKET_NOTIFICATION_CHANNEL,
            payload,
        )
    )


async def redis_websocket_listener(manager) -> None:
    """Listen for notifications and deliver them to local sockets."""

    while True:
        pubsub = None

        try:
            pubsub = redis_client.pubsub()

            await asyncio.to_thread(
                pubsub.subscribe,
                WEBSOCKET_NOTIFICATION_CHANNEL,
            )

            log.info("Redis WebSocket Pub/Sub listener subscribed")

            while True:
                event = await asyncio.to_thread(
                    pubsub.get_message,
                    ignore_subscribe_messages=True,
                    timeout=1.0,
                )

                if not event or event.get("type") != "message":
                    continue

                try:
                    payload = json.loads(event["data"])

                    if not isinstance(payload, dict):
                        raise ValueError("Invalid payload")

                    email = payload.get("email")
                    message = payload.get("message")

                    if (
                        not isinstance(email, str)
                        or not email.strip()
                        or not isinstance(message, str)
                    ):
                        raise ValueError("Invalid notification fields")

                    await manager.send_personal_message(email, message)

                except (ValueError, TypeError, KeyError):
                    log.warning("Ignoring invalid WebSocket Pub/Sub message")

        except asyncio.CancelledError:
            raise

        except Exception:
            log.exception("Redis WebSocket Pub/Sub listener failed")

        finally:
            if pubsub is not None:
                try:
                    await asyncio.to_thread(pubsub.close)
                except Exception:
                    log.exception("Failed to close Redis Pub/Sub connection")

        await asyncio.sleep(2)
