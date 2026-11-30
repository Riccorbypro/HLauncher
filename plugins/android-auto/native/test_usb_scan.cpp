// Exercise USBHub with an in-memory device list. No libusb context or phone.
#include <aasdk/USB/USBHub.hpp>
#include <aasdk/USB/USBWrapper.hpp>
// Assertions in this executable are the test expectations, including in a Release build.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <iostream>

using namespace aasdk::usb;

class USB : public USBWrapper {
public:
    USB() : USBWrapper(nullptr) {}
    libusb_device *hub = reinterpret_cast<libusb_device *>(1);
    libusb_device *ordinary = reinterpret_cast<libusb_device *>(2);
    libusb_device *accessory = reinterpret_cast<libusb_device *>(3);
    libusb_device *carlinkit = reinterpret_cast<libusb_device *>(4);
    DeviceList attached;
    bool registered = false;
    int scans = 0;
    int opens = 0;

    HotplugCallbackHandle hotplugRegisterCallback(
        libusb_hotplug_event event, libusb_hotplug_flag flags, int, int, int,
        libusb_hotplug_callback_fn callback, void *ctx) override {
        assert(event == LIBUSB_HOTPLUG_EVENT_DEVICE_ARRIVED);
        assert(flags == LIBUSB_HOTPLUG_NO_FLAGS && callback && ctx);
        registered = true;
        return std::make_shared<libusb_hotplug_callback_handle>(1);
    }

    ssize_t getDeviceList(DeviceListHandle &devices) override {
        assert(registered);
        ++scans;
        devices = std::make_shared<DeviceList>(attached);
        return attached.size();
    }

    int getDeviceDescriptor(libusb_device *dev, libusb_device_descriptor &desc) override {
        desc = {};
        if (dev == hub) desc.bDeviceClass = LIBUSB_CLASS_HUB;
        if (dev == carlinkit) desc.idVendor = 0x1314;
        if (dev == accessory) {
            desc.idVendor = 0x18d1;
            desc.idProduct = 0x2d00;
        }
        return 0;
    }

    int open(libusb_device *device, DeviceHandle &handle) override {
        assert(device != hub && device != carlinkit);
        ++opens;
        handle = DeviceHandle(reinterpret_cast<libusb_device_handle *>(device), [](auto *) {});
        return 0;
    }
};

class Query : public IAccessoryModeQueryChain {
public:
    Promise::Pointer pending;
    void start(DeviceHandle, Promise::Pointer promise) override { pending = std::move(promise); }
    void cancel() override {
        if (pending) {
            pending->reject(aasdk::error::Error(aasdk::error::ErrorCode::OPERATION_ABORTED));
            pending.reset();
        }
    }
};

class Queries : public IAccessoryModeQueryChainFactory {
public:
    int starts = 0;
    IAccessoryModeQueryChain::Pointer create() override {
        ++starts;
        return std::make_shared<Query>();
    }
};

int main() {
    for (const bool alreadyAccessory : {true, false}) {
        USB usb;
        Queries queries;
        boost::asio::io_service io;
        boost::asio::io_service::strand strand(io);
        auto hub = std::make_shared<USBHub>(usb, io, queries);
        auto promised = IUSBHub::Promise::defer(strand);
        bool found = false;
        promised->then([&found](DeviceHandle handle) { assert(handle); found = true; },
                       [](auto) { assert(false); });
        usb.attached = {usb.hub, usb.carlinkit, alreadyAccessory ? usb.accessory : usb.ordinary};
        hub->start(promised);
        auto drain = [&io] { io.restart(); io.run(); };
        drain();
        assert(usb.scans == 1 && usb.opens == 1);
        assert(found == alreadyAccessory);
        if (!alreadyAccessory) {
            hub->scanConnectedDevices();
            drain();
            assert(!found && usb.opens == 1 && queries.starts == 1);
            usb.attached = {usb.hub, usb.carlinkit, usb.accessory};
            hub->scanConnectedDevices();
            drain();
            assert(found && usb.opens == 2);
        }
        const auto lastScan = usb.scans;
        hub->scanConnectedDevices();
        drain();
        assert(usb.scans == lastScan);
        hub->cancel();
        drain();
    }
    std::cout << "USB startup snapshot, single AOA probe and idle-only rescan passed\n";
}
