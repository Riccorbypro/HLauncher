# KTuner Gauges

Experimental USB gauges for the KTunerFlash V1.2, using the field decoder verified
on the Civic Si. Install and enable as a normal API 1 external plugin.

Swipe left/right or tap the bottom arrows to change pages. Engine has six gauges,
Drive & mixture has five, and Fuel & knock has four. Back returns to Home.
Temperatures use Celsius, speed uses km/h and MAP uses absolute kPa. AFR uses a
14.7 gasoline equivalent. Cold oxygen readings can be defaults or saturated.

The USB reader polls again immediately after a complete reply with a 1 ms FTDI
latency timer. A separate process keeps acquisition independent of rendering.
The display presents the newest sample whenever a framebuffer slot is free.
There is no fixed polling interval or needle smoothing. The header shows the
measured USB reply rate. Missing fields show dashes. Missing packets and disconnects retain the last readings.
Leaving the app closes USB and restores its serial configuration and latency.
Stop the standalone KTuner terminal dashboard before opening this plugin.

The UART parser retains partial frames and extra replies across calls. Missing
replies and physical USB disconnects retain the last sample while retrying
device discovery. The connection status continues to reflect the USB state.
