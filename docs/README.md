# jolpica-f1 Documentation

jolpica-f1 is an open-source API for querying Formula 1 data. It is the successor to the Ergast F1 API, containing backwards compatible endpoints for the soon to be deprecated API.

---
| Important information
|-
| [Rate Limits](/docs/rate_limits.md)
| [Differences to Ergast](/docs/ergast_differences.md)

---

## Endpoints and Documentation:
For any gaps found within our documentation, please check the Ergast docs [here](http://ergast.com/mrd/).

| Endpoint                                              | Route |
|-----                                                  |-----|
| [Circuits](/docs/endpoints/circuits.md)               | `/ergast/f1/circuits/`|
| [Constructors](/docs/endpoints/constructors.md)       | `/ergast/f1/constructors/` |
| [Constructor Standings](/docs/endpoints/constructorStandings.md)  | `/ergast/f1/{season}/constructorstandings/` |
| [Drivers](/docs/endpoints/drivers.md)                 | `/ergast/f1/drivers/` |
| [Driver Standings](/docs/endpoints/driverStandings.md)| `/ergast/f1/{season}/driverstandings/` |
| [Laps](/docs/endpoints/laps.md)                       | `/ergast/f1/{season}/{round}/laps/` |
| [Pitstops](/docs/endpoints/pitstops.md)               | `/ergast/f1/{season}/{round}/pitstops/` |
| [Qualifying](/docs/endpoints/qualifying.md)           | `/ergast/f1/{season}/qualifying/` |
| [Races](/docs/endpoints/races.md)                     | `/ergast/f1/races/` |
| [Results](/docs/endpoints/results.md)                 | `/ergast/f1/results/` |
| [Seasons](/docs/endpoints/seasons.md)                 | `/ergast/f1/seasons/` |
| [Sprint](/docs/endpoints/sprint.md)                   | `/ergast/f1/sprint/` |
| [Status](/docs/endpoints/status.md)                   | `/ergast/f1/status/` |

**Note**: All endpoints should either end with a `/` or `.json`

---

## Query Parameters

These parameters are shared between all API endpoints

`limit` - Maximum number of results results returned. Defaults to 30. Max is 100

`offset` - Allows you to offset the results by the specified number for pagination. Defaults to 0.

---

## Custom User Agent
We require a custom user agent to be set when using our API. This is to help us keep the API available and performant for everyone. A good user agent should contain a identifying app name followed by a version number, this means if a bad version of your project is released we're able to only block badly behaving versions instead of your whole app. You should also include the versions of other relevant software where applicable, for example the FastF1 version. 

An example of a great User Agent: `MyGreatF1App/1.2.3 FastF1/1.2.2`

If you cannot control the user agent (for example in a browser), it may help to send a referer instead, such as with `referrerPolicy: 'origin'` in `fetch`.

### Node
```javascript
const version = '1.0.0';
fetch('https://yourdomain.com', {
  headers: { 'User-Agent': `YourAppName/${version}` }
});
```

### Python
```python
version = "1.0.0"
requests.get(
    "https://yourdomain.com",
    headers={"User-Agent": f"YourAppName/{version}"},
)
```

#### FastF1
```python
import fastf1.ergast.interface

version = "1.0.0"
fastf1.ergast.interface.HEADERS["User-Agent"] = f"YourAppName/{version}" + fastf1.ergast.interface.HEADERS["User-Agent"]
```


---

## Common Response Fields:

These are field definitions that you will receive in the response for any call:

`MRData` : The root object of the json response.

`MRData.series` : The racing series of the results (always `f1`).

`MRData.xmlns` : Blank, provided for compatibility with legacy ergast API.

`MRData.url` : The API URL that the returned data was retrived from (without query paramters).

`MRData.limit` : The limit used for this call. May be different from the query parameter set in some cases.

`MRData.offset` : The result offset of this call.

`MRData.total` : The total number of items available from the endpoint.

---
