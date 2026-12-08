from calibre.customize import InterfaceActionBase


class KoboLibraryCheck(InterfaceActionBase):
    name = 'Kobo Library Check'
    description = 'Compare a connected Kobo with a saved calibre virtual library.'
    author = 'CodingWithCalvin'
    version = (1, 2, 1)
    minimum_calibre_version = (7, 6, 0)
    supported_platforms = ['windows', 'osx', 'linux']
    actual_plugin = 'calibre_plugins.kobo_library_check.action:KoboLibraryCheckAction'
