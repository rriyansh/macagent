#if os(macOS)
import Foundation
import Security

struct ProviderCredentials {
    enum Failure: Error { case invalidKey, keychainUnavailable }

    private static let identity: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "dev.macagent.provider",
        kSecAttrAccount as String: "openai",
        kSecAttrSynchronizable as String: false,
    ]

    static func saveOpenAIKey(_ key: String) throws {
        let bytes = Array(key.utf8)
        guard (8...256).contains(bytes.count), bytes.allSatisfy({
            (48...57).contains($0) || (65...90).contains($0) ||
            (97...122).contains($0) || $0 == 45 || $0 == 95
        }) else { throw Failure.invalidKey }

        var item = identity
        item[kSecValueData as String] = Data(bytes)
        let added = SecItemAdd(item as CFDictionary, nil)
        if added == errSecSuccess { return }
        if added == errSecDuplicateItem {
            let attributes = [kSecValueData as String: Data(bytes)]
            if SecItemUpdate(identity as CFDictionary, attributes as CFDictionary) == errSecSuccess { return }
        }
        throw Failure.keychainUnavailable
    }

    static func forgetOpenAIKey() throws {
        let removed = SecItemDelete(identity as CFDictionary)
        guard removed == errSecSuccess || removed == errSecItemNotFound else {
            throw Failure.keychainUnavailable
        }
    }
}
#endif
