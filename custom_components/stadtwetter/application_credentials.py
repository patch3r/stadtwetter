"""Netatmo sign-in through application credentials (your own Netatmo app)."""

from homeassistant.components.application_credentials import AuthorizationServer
from homeassistant.core import HomeAssistant

from .const import NETATMO_AUTHORIZE, NETATMO_TOKEN


async def async_get_authorization_server(hass: HomeAssistant) -> AuthorizationServer:
    """Return the Netatmo authorization server."""
    return AuthorizationServer(authorize_url=NETATMO_AUTHORIZE, token_url=NETATMO_TOKEN)


async def async_get_description_placeholders(hass: HomeAssistant) -> dict[str, str]:
    """Return the links shown in the application credentials dialog."""
    return {
        "netatmo_url": "https://dev.netatmo.com/apps",
        "redirect_url": "https://my.home-assistant.io/redirect/oauth",
    }
