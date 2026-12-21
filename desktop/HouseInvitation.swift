import Foundation

/// External URLs can request a person. They cannot carry an action, account or message.
enum HouseInvitation: String {
    case qing, yan

    init?(urls: [URL], preview: Bool) {
        guard !preview, urls.count == 1 else { return nil }
        switch urls[0].absoluteString {
        case "personal-os://home/qing": self = .qing
        case "personal-os://home/yan": self = .yan
        default: return nil
        }
    }

    var name: String { self == .qing ? "晴" : "砚" }
}
