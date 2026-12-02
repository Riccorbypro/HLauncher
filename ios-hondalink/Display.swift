// SPDX-License-Identifier: GPL-3.0-only
import UIKit

final class Display: UIView {
    private let probe: Probe
    private let localPreview: Bool
    private var localPoint: CGPoint?
    private let ink = UIColor(red: 0.88, green: 0.93, blue: 0.96, alpha: 1)
    private let muted = UIColor(red: 0.57, green: 0.68, blue: 0.75, alpha: 1)
    private let colors: [UIColor] = [.systemMint, .systemOrange]

    init(probe: Probe, localPreview: Bool) {
        self.probe = probe
        self.localPreview = localPreview
        super.init(frame: .zero)
        backgroundColor = UIColor(red: 0.04, green: 0.08, blue: 0.12, alpha: 1)
        isOpaque = true
        probe.watch(self)
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ rect: CGRect) {
        guard let context = UIGraphicsGetCurrentContext() else { return }
        let width = bounds.width
        let height = bounds.height
        let edge = max(12, min(width, height) * 0.045)
        let size = max(12, min(22, height * 0.043))
        context.setStrokeColor(muted.withAlphaComponent(0.22).cgColor)
        context.stroke(bounds.insetBy(dx: 1, dy: 1))
        for i in 1...3 {
            let fraction = CGFloat(i) / 4
            context.move(to: CGPoint(x: width * fraction, y: 0))
            context.addLine(to: CGPoint(x: width * fraction, y: height))
            context.move(to: CGPoint(x: 0, y: height * fraction))
            context.addLine(to: CGPoint(x: width, y: height * fraction))
        }
        context.strokePath()

        if !localPreview && probe.staticHDMI {
            let bands: [UIColor] = [.white, .systemYellow, .systemCyan, .systemGreen,
                                   .magenta, .systemRed, .systemBlue, .black]
            for (index, color) in bands.enumerated() {
                context.setFillColor(color.cgColor)
                let bandWidth = width / CGFloat(bands.count)
                context.fill(CGRect(x: CGFloat(index) * bandWidth, y: height * 0.29,
                                    width: bandWidth, height: height * 0.42))
            }
            drawText("Static HDMI pattern   •   \(probe.display)", size: size, color: ink,
                     in: CGRect(x: edge, y: edge, width: width - 2 * edge, height: size * 3))
            return
        }

        drawText("HondaLink Probe", size: size * 1.55, color: ink, weight: .bold,
                 in: CGRect(x: edge, y: edge, width: width - 2 * edge, height: size * 2))
        drawText("\(probe.status)  •  \(probe.display)", size: size, color: muted,
                 in: CGRect(x: edge, y: edge + size * 2.2, width: width - 2 * edge, height: size * 2.8))
        let detail = probe.frames > 0 ? "\(probe.frames) radio frames  •  \(probe.lastTouch)" : probe.lastTouch
        drawText(detail, size: size, color: ink,
                 in: CGRect(x: edge, y: height - edge - size * 4.9, width: width - 2 * edge, height: size * 2.5))
        drawText(probe.vehicleText, size: size * 0.9, color: muted,
                 in: CGRect(x: edge, y: height - edge - size * 2.35, width: width - 2 * edge, height: size * 2.35))

        if let localPoint { drawMarker(localPoint, color: .systemGray, text: "Phone", active: false) }
        for (slot, point) in probe.markers {
            let position = CGPoint(x: point.x * (width - 1), y: point.y * (height - 1))
            drawMarker(position, color: colors[slot], text: "Radio \(slot + 1)",
                       active: probe.activeTouches.contains(slot))
        }
    }

    private func drawMarker(_ point: CGPoint, color: UIColor, text: String, active: Bool) {
        let dot = CGRect(x: point.x - 12, y: point.y - 12, width: 24, height: 24)
        let circle = UIBezierPath(ovalIn: dot)
        if active {
            color.withAlphaComponent(0.45).setFill()
            circle.fill()
        }
        color.setStroke()
        circle.lineWidth = 2
        circle.stroke()
        drawText(text, size: 12, color: color, weight: .semibold,
                 in: CGRect(x: max(2, min(bounds.width - 64, point.x + 15)),
                            y: max(2, min(bounds.height - 20, point.y - 24)), width: 62, height: 18))
    }

    private func drawText(_ text: String, size: CGFloat, color: UIColor,
                          weight: UIFont.Weight = .medium, in box: CGRect) {
        let attributes: [NSAttributedString.Key: Any] = [
            .font: UIFont.monospacedSystemFont(ofSize: size, weight: weight),
            .foregroundColor: color,
        ]
        (text as NSString).draw(with: box, options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine],
                                attributes: attributes, context: nil)
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard localPreview else { return }
        localPoint = touches.first?.location(in: self)
        setNeedsDisplay()
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        touchesBegan(touches, with: event)
    }
}

final class PhoneViewController: UIViewController {
    private let probe: Probe

    init(probe: Probe) {
        self.probe = probe
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { nil }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        let display = Display(probe: probe, localPreview: true)
        probe.carPlayViewer.setPhone(display)
        let reconnect = UIButton(type: .system)
        reconnect.setTitle("Reconnect", for: .normal)
        reconnect.addAction(UIAction { [weak self] _ in self?.probe.reconnect() }, for: .touchUpInside)
        let log = UIButton(type: .system)
        log.setTitle("Connection Log", for: .normal)
        log.addAction(UIAction { [weak self] _ in self?.showLog() }, for: .touchUpInside)
        let hdmi = UIButton(type: .system)
        hdmi.setTitle("HDMI Test", for: .normal)
        hdmi.addAction(UIAction { [weak self] _ in self?.showHDMIOptions() }, for: .touchUpInside)
        let carPlay = UIButton(type: .system)
        carPlay.setTitle("CarPlay", for: .normal)
        carPlay.addAction(UIAction { [weak self] _ in self?.showCarPlay() }, for: .touchUpInside)
        let buttons = UIStackView(arrangedSubviews: [reconnect, carPlay, hdmi, log])
        buttons.distribution = .fillEqually
        let stack = UIStackView(arrangedSubviews: [display, buttons])
        stack.axis = .vertical
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: safe.topAnchor),
            stack.bottomAnchor.constraint(equalTo: safe.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: safe.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
            buttons.heightAnchor.constraint(equalToConstant: 44),
        ])
    }

    private func showHDMIOptions() {
        let dialog = UIAlertController(
            title: "HDMI Test",
            message: "Selected mode: \(probe.hdmiChoice.rawValue). Replug HDMI after choosing a mode.",
            preferredStyle: .alert)
        for choice in HDMIChoice.allCases {
            dialog.addAction(UIAlertAction(title: choice.rawValue, style: .default) { [weak self] _ in
                self?.probe.selectHDMI(choice)
            })
        }
        let patternTitle = probe.staticHDMI ? "Show live canvas" : "Show static color bars"
        dialog.addAction(UIAlertAction(title: patternTitle, style: .default) { [weak self] _ in
            self?.probe.toggleStaticHDMI()
        })
        dialog.addAction(UIAlertAction(title: "Close", style: .cancel))
        present(dialog, animated: true)
    }

    private func showCarPlay() {
        let dialog = UIAlertController(
            title: "CarPlay",
            message: "Test whether this iPhone can start a local session, or open a receiver’s viewer link.",
            preferredStyle: .alert)
        dialog.addTextField {
            $0.placeholder = "https://…"
            $0.keyboardType = .URL
            $0.autocorrectionType = .no
            $0.autocapitalizationType = .none
        }
        dialog.addAction(UIAlertAction(title: "Open Viewer", style: .default) { [weak self, weak dialog] _ in
            guard let self else { return }
            guard let input = dialog?.textFields?.first?.text,
                  let url = CarPlayViewer.viewerURL(input) else {
                let error = UIAlertController(title: "Use an HTTPS viewer link",
                    message: "HTTP also works for localhost on this iPhone.", preferredStyle: .alert)
                error.addAction(UIAlertAction(title: "OK", style: .default))
                self.present(error, animated: true)
                return
            }
            if self.probe.staticHDMI { self.probe.toggleStaticHDMI() }
            self.probe.startCarPlayViewer(url)
        })
        dialog.addAction(UIAlertAction(title: "Test This iPhone", style: .default) { [weak self] _ in
            self?.probe.testCarPlayBootstrap()
        })
        dialog.addAction(UIAlertAction(title: "Test Local USB Service", style: .default) { [weak self] _ in
            self?.probe.testCarPlayUSBService()
        })
        if probe.carPlayViewer.isPlaying {
            dialog.addAction(UIAlertAction(title: "Stop Viewer", style: .destructive) { [weak self] _ in
                self?.probe.carPlayViewer.stop()
            })
        }
        dialog.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        present(dialog, animated: true)
    }

    private func showLog() {
        let text = probe.log.joined(separator: "\n")
        let controller = UIViewController()
        controller.title = "Connection Log"
        let field = UITextView()
        field.text = text
        field.font = .monospacedSystemFont(ofSize: 13, weight: .regular)
        field.isEditable = false
        controller.view = field
        controller.navigationItem.leftBarButtonItem = UIBarButtonItem(
            systemItem: .done, primaryAction: UIAction { [weak self] _ in self?.dismiss(animated: true) })
        controller.navigationItem.rightBarButtonItem = UIBarButtonItem(
            title: "Copy", primaryAction: UIAction { _ in UIPasteboard.general.string = text })
        present(UINavigationController(rootViewController: controller), animated: true)
    }
}
