# HomeAssistant-EPG
![icon](/images/icon@2x.png)


[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg?style=for-the-badge)](https://github.com/hacs/integration)

Home Assistant integration for EPG (Electronic Program Guide) sensors. It reads XMLTV feeds from a self-hosted EPG server on your network, such as Dispatcharr, and exposes current and upcoming TV programming as Home Assistant sensors.

## Features
- Retrieve XMLTV data from a configurable self-hosted feed URL.
- Select which channels to expose as sensors.
- Easy integration with Home Assistant's Lovelace UI to display TV programming data.

## Prerequisites
- **Home Assistant**: Ensure you have Home Assistant installed.
- **HACS**: [Home Assistant Community Store](https://hacs.xyz/) (recommended for easy installation).
- **Self-hosted XMLTV server**: For example, Dispatcharr configured to provide a feed reachable by Home Assistant.
  
## Installation 

### Installation via HACS (Recommended)
1. Open HACS in your Home Assistant dashboard.
2. Search for "HomeAssistant-EPG" in HACS and install it.

[![My Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?repository=HomeAssistant-EPG&owner=yohaybn)

### Manual Installation
1. Download the repository.
2. Copy the `custom_components/epg` folder into your Home Assistant configuration directory under `custom_components`.



## Configuration

### Using the Config Flow

The integration now uses Home Assistant's UI configuration flow, making it easier to set up and manage. Follow these steps to configure:

1.  Go to **Settings > Devices & Services** in Home Assistant.
    
2.  Click **Add Integration** and search for "EPG".
    
3.  Follow the prompts:
    
    -   **XMLTV feed URL**: Enter the XMLTV output URL from your EPG server (for example, `http://<server-ip>:<port>/<xmltv-path>`).
        
    -   **Track Full Schedule**: Enable this to include two days of programmes and descriptions in the existing channel sensors. This may increase database size.

4.  All channels are selected by default and sorted by channel number; deselect any channels you do not want to track.
    
5.  Complete the setup to create sensors for the selected channels.

The EPG server is installed and managed separately from this Home Assistant integration. Make sure the XMLTV feed URL is accessible from the Home Assistant host; when both services use Docker, use a shared network/service address where applicable. Existing entries created with the former Open EPG flow must be updated with the self-hosted server's XMLTV URL in the integration options.

For an existing entry, open **Settings > Devices & Services > HA-EPG > Configure** and enable **Track Full Schedule** to retain the full `today` and `tomorrow` schedules on channel sensors.

## Assist Integration

Expose the channel sensor entities that Assist should be able to query in **Settings > Voice assistants > Expose**. HA-EPG contributes two read-only tools to Home Assistant's Assist LLM API: `epg__get_programme` looks up what's airing on a channel at a specific date and time, while `epg__search_programmes` searches current and future listings by show, team, event, or topic, optionally within a channel and date window. A title search includes a matching programme already airing unless a future-only start time is specified. The search tool can also list a channel's schedule for a date window when no programme name is given. Results are limited to the ten soonest matches.

Conversation agents must support Home Assistant's LLM tools. For an external MCP client, configure Home Assistant's MCP Server integration to use the **Assist** API. The basic `GetLiveContext` result only includes entity state and does not provide these schedule tools by itself. The existing channel sensors and their schedule attributes remain available for dashboards; no extra sensors or custom prompt are required.

## Services

The following services are implemented by the component:
### Update Channels

**Service Name:** `epg.update_channels`

**Description:** Force update Guide file.

**Fields:**

| Name       | Description                         | Required | Selector Type |
|------------|-------------------------------------|----------|---------------|
| `entry_id` | The ID of the config_entry to update| true     | Config Entry (filtered by 'epg' integration) |

**Example Service Call:**
You can call this service from the Developer Tools -> Services menu in Home Assistant.

```yaml
service: epg.update_channels
data:
  entry_id: a9dcc3edcdd1e421c62ea735a9747cd6 # Replace with the actual ID of your EPG config entry
```

### Search EPG Program Service


**Service Name:** `Search EPG Program`

**Description:** Searches for a program title across configured EPG channels and returns matching schedules directly in the response.

**Fields:**

| Name          | Description                                                                  | Required | Example        | Selector Type |
|---------------|------------------------------------------------------------------------------|----------|----------------|---------------|
| `title`       | The program title to search for (case-insensitive,**supports regex**).          | true     | "News at Ten"  | Text input    |
| `channel_name`| (Optional) Filter results to only this specific channel name (exact match, case-sensitive from guide data). | false    | "BBC One HD"   | Text input    |
| `date_filter` | (Optional) Filter results by date. 'any' includes 'today' and 'tomorrow'.  | false    | 'today'        | Select input  |

**Example Service Call:**

```yaml
service: epg.search_program
data:
  title: "Good Men"
  channel_name: "AMC - Canada HD"  #Optional
  date_filter: "today"  #Optional

```

**Example Service Response:**

The service will return a list of matching programs with their details.
```yaml
results:
  - channel_name: AMC - Canada HD
    title: A Few Good Men
    description: >-
      Navy lawyers (Tom Cruise, Demi Moore) defend two Marines accused of
      killing a private at the naval station at Guantanamo Bay, Cuba. Starring
      Tom Cruise, Jack Nicholson, Demi Moore.
    start_time: "14:30"
    end_time: "17:30"
    date: "2025-04-27"
    start_datetime_iso: "2025-04-27T14:30:00"


```

## Displaying Television Programming in Lovelace
Recommended: For a more visually appealing and feature-rich display of your EPG data, it's highly recommended to use the [Lovelace EPG Card](https://github.com/yohaybn/lovelace-epg-card).  This custom card is specifically designed to work seamlessly with the HomeAssistant-EPG integration and provides a dynamic timeline view of your TV programming.
![lovlace card image](https://github.com/yohaybn/lovelace-epg-card/blob/main/images/screenshot.png))

Alternative (Basic Markdown Example):  If you prefer a simpler approach, you can use the following example to display today’s programming on a Lovelace card using Markdown:

```
type: markdown
content: |

  {% for time in states.sensor.epg_an_hui_wei_shi.attributes.today -%}
    {% set program=states.sensor.epg_an_hui_wei_shi.attributes.today[time] %}
     <details>  
     <summary>{{time}}: {{ program.title}}</summary>
      {{ program.desc}}
    </details>
   {%- endfor %}.
title: today

```
## Troubleshooting
- **Full Schedule Error**: If using full_schedule: true, you may encounter size limit issues in Home Assistant’s database. If so, set full_schedule: false.
- **Missing Channels**: Ensure you’re using the correct file ID, especially for custom files.


## Reporting Issues

If you encounter any problems or need assistance, you can open an issue on the [GitHub repository](https://github.com/yohaybn/HomeAssistant-EPG/issues). To help us debug the issue, please enable debug logging for the integration and provide relevant logs:

### Enabling Debug Logging

1.  Enable debug in the UI or add the following to your `configuration.yaml` file:
    
    ```
    logger:
      default: warning
      logs:
        custom_components.epg: debug
    ```
    
2.  Restart Home Assistant to apply the changes.
    
3.  Reproduce the issue and check the logs in **Settings > System > Logs** or the `home-assistant.log` file in your configuration directory.
    

### Providing Logs

When opening an issue, include:

-   A detailed description of the problem.
    
-   Steps to reproduce the issue.
    
-   Relevant logs from Home Assistant with debug mode enabled for the integration.


### Donate
[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/yohaybn)

If you find it helpful or interesting, consider supporting me by buying me a coffee or starring the project on GitHub! ☕⭐
Your support helps me improve and maintain this project while keeping me motivated. Thank you! ❤️


