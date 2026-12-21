// Compile together with desktop/HouseInvitation.swift. No running app is required.
import Foundation

@main
enum InvitationCheck {
    static func main() {
        func visit(_ links: [String], preview: Bool = false) -> HouseInvitation? {
            HouseInvitation(urls: links.map { URL(string: $0)! }, preview: preview)
        }
        let base = "personal-os://home/"
        precondition(visit([base+"qing"]) == .qing)
        precondition(visit([base+"yan"]) == .yan)
        precondition(visit([base+"qing"], preview: true) == nil)
        precondition(visit([base+"qing", base+"yan"]) == nil)
        precondition(visit([]) == nil)
        for bad in ["qing/", "yan?send=hi", "yan#hello", "yan/..", "y%61n", "task", "", "dispatch"] {
            precondition(visit([base+bad]) == nil)
        }
        for bad in ["personal-os://me@home/qing", "personal-os://home:1/yan", "https://home/qing"] {
            precondition(visit([bad]) == nil)
        }
        print("PASS · two navigation-only routes · no arguments, credentials, batches or Preview")
    }
}
