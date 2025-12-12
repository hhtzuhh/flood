API Key
Planet API keys provide access to the platform using a simple fixed string bearer key. API keys grant access to the platform equivalent to that of the key's owner, and should be protected as being as sensitive as the owner's password. If your API key is exposed, contact Planet Technical Support.

API Key Long-term Support
Planet intends to eventually deprecate API keys in favor of OAuth2 mechanisms. No specific timeframe has been set for deprecating API keys, but you should use OAuth2 mechanisms where possible.

Today, that means that if you are interacting with the Planet CLI and SDK for Python, we recommend using the Authorization Code Grant workflow instead of using an API key.

API Key Compatibility
Planet API keys will work for Planet APIs underneath api.planet.com, but will not work for APIs on services.sentinel-hub.com. There is no plan for API keys to ever be supported by APIs underneath services.sentinel-hub.com.

Obtaining Your API Key
Your API key can be found on your Account page under the My Settings tab. You may only have one active API key at a time.

Deprecation Notice
Version 1 and Version 2 of the SDK allowed for API keys to be retrieved using the CLI's planet auth init command, or by calling SDK Python functions and providing a username and password. This has been deprecated in version 3 of the SDK. The SDK and the CLI still support API key authentication, but you must obtain the API key through the account application.

Using Planet API Keys
APIs under the api.planet.com domain accept API keys using several mechanisms:

HTTP Basic Authentication - Basic HTTP Authentication (described in RFC 7617), API keys are presented to the APIs by setting the username to the API key. The password should be left empty.
Authorization HTTP Header - The Authorization header, API keys are presented to the APIs with the api-key scheme.
Authorization: api-key <api_key>

URL query parameter - URL query parameters, API keys are presented to the APIs using the api_key parameter.
Most APIs accept HTTP Basic and this method is preferred. Many accept multiple methods, but some may only accept the Authorization header or URL query parameter. Where supported, the URL query parameter has been implemented to support limitations present in many tile streaming clients where modifying HTTP headers may be difficult. Refer to specific API documentation for details on what methods are supported.

note
For the following examples, see SDK Configuration for details on environmental factors that may impact SDK and CLI behavior in these examples.

Python SDK and CLI
The Planet SDK and the CLI can be initialized to use a specific API key as follows:

CLI
Python SDK
Initialize the CLI to use the specifed API key
planet auth login --auth-api-key ${PL_API_KEY}

HTTP Basic Auth
The SDK uses HTTP Basic when configured to use an API key. Once configured to use API Key based authentication, no additional steps are required.

CURL
CURL + CLI
Use API Key obtained from the your settings page with CURL
curl -u "${PL_API_KEY}:" https://api.planet.com/data/v1/searches

Authorization Header
The SDK does not use the Authorization header to pass API keys. This method is only available when using CURL directly, or when the client uses their own HTTP client to make Planet API calls.

CURL
CURL + CLI
Use API Key obtained from your settings page with CURL
curl -H "Authorization: api-key ${PL_API_KEY}" https://api.planet.com/data/v1/searches

URL Parameter
The SDK does not use URL parameters to pass API keys. This method is only available when using CURL directly, or when the client uses their own HTTP client to make Planet API calls.

CURL
CURL + CLI
Use API Key obtained from the user's settings page with CURL
curl "https://api.planet.com/basemaps/v1/mosaics?api_key=${PL_API_KEY}"

How the CLI and SDK Resolve Authentication Configuration
The Planet CLI and SDK for Python may load its configuration from a number of sources, depending on the runtime environment and how the SDK or CLI was invoked.

A number of environment variables and configuration files may impact the behavior of the SDK and the CLI in these examples. See the SDK Configuration documentation for details, including how to clear any previously configured settings.

